use std::collections::BTreeSet;
use std::ffi::c_void;
use std::fs::File;
use std::io::Write;
use std::os::fd::{AsRawFd, FromRawFd, IntoRawFd, RawFd};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::PathBuf;
use std::ptr;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use vmm_sys_util::sock_ctrl_msg::ScmSocket;

const UFFD_EVENT_PAGEFAULT: u8 = 0x12;
const UFFD_EVENT_REMOVE: u8 = 0x15;
const UFFDIO_UNREGISTER: libc::c_ulong = 0x8010_aa01;
const UFFDIO_COPY: libc::c_ulong = 0xc028_aa03;

#[repr(C)]
struct UffdioRange {
    start: u64,
    len: u64,
}

#[repr(C)]
struct UffdioCopy {
    dst: u64,
    src: u64,
    len: u64,
    mode: u64,
    copy: i64,
}

#[derive(Debug)]
enum UffdEvent {
    Pagefault { addr: u64 },
    Remove { start: u64, end: u64 },
    Other,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct GuestRegionUffdMapping {
    base_host_virt_addr: u64,
    size: usize,
    offset: u64,
    page_size: usize,
}

impl GuestRegionUffdMapping {
    fn contains_addr(&self, addr: u64) -> bool {
        addr >= self.base_host_virt_addr && addr < self.base_host_virt_addr + self.size as u64
    }

    fn contains_offset(&self, offset: u64) -> bool {
        offset >= self.offset && offset < self.offset + self.size as u64
    }
}

#[derive(Default, Debug, Serialize)]
struct HandlerStats {
    predicted_pages: usize,
    preloaded_pages: usize,
    preloaded_bytes: usize,
    on_demand_faults: usize,
    on_demand_pages: usize,
    on_demand_bytes: usize,
    remove_events: usize,
    eexist_pages: usize,
    skipped_offsets: usize,
    started: bool,
    preload_done: bool,
    elapsed_ms: f64,
    error: String,
}

#[derive(Debug)]
struct Args {
    sock: PathBuf,
    mem_file: PathBuf,
    page_manifest: Option<PathBuf>,
    stats: Option<PathBuf>,
}

impl Args {
    fn parse() -> Self {
        let mut sock = None;
        let mut mem_file = None;
        let mut page_manifest = None;
        let mut stats = None;
        let mut args = std::env::args().skip(1);
        while let Some(arg) = args.next() {
            match arg.as_str() {
                "--sock" => sock = args.next().map(PathBuf::from),
                "--mem-file" => mem_file = args.next().map(PathBuf::from),
                "--page-manifest" => page_manifest = args.next().map(PathBuf::from),
                "--stats" => stats = args.next().map(PathBuf::from),
                _ => panic!("unknown argument: {arg}"),
            }
        }
        Self {
            sock: sock.expect("--sock is required"),
            mem_file: mem_file.expect("--mem-file is required"),
            page_manifest,
            stats,
        }
    }
}

#[derive(Debug)]
struct BackingMemory {
    ptr: *mut u8,
    size: usize,
}

impl BackingMemory {
    fn map(file: &File) -> Self {
        let size = file.metadata().expect("cannot stat mem file").len() as usize;
        let ret = unsafe {
            libc::mmap(
                ptr::null_mut(),
                size,
                libc::PROT_READ,
                libc::MAP_PRIVATE,
                file.as_raw_fd(),
                0,
            )
        };
        if ret == libc::MAP_FAILED {
            panic!("mmap on backing file failed");
        }
        Self {
            ptr: ret.cast(),
            size,
        }
    }
}

impl Drop for BackingMemory {
    fn drop(&mut self) {
        unsafe {
            libc::munmap(self.ptr.cast(), self.size);
        }
    }
}

#[derive(Debug)]
struct UffdHandler {
    mem_regions: Vec<GuestRegionUffdMapping>,
    page_size: usize,
    backing_buffer: *const u8,
    uffd: RawUffd,
}

impl UffdHandler {
    fn from_stream(stream: &UnixStream, backing: &BackingMemory) -> Self {
        let (body, file) = get_mappings_and_file(stream);
        let mem_regions = serde_json::from_str::<Vec<GuestRegionUffdMapping>>(&body)
            .unwrap_or_else(|_| panic!("cannot parse UFFD mappings: {body}"));
        let first = mem_regions.first().expect("empty UFFD mapping list");
        let page_size = first.page_size;
        let uffd = unsafe { RawUffd::from_raw_fd(file.into_raw_fd()) };
        Self {
            mem_regions,
            page_size,
            backing_buffer: backing.ptr,
            uffd,
        }
    }

    fn read_event(&mut self) -> std::io::Result<Option<UffdEvent>> {
        self.uffd.read_event()
    }

    fn unregister_range(&mut self, start: *mut c_void, end: *mut c_void) {
        let len = unsafe { end.offset_from_unsigned(start) };
        self.uffd.unregister(start as u64, len as u64).expect("UFFD unregister failed");
    }

    fn serve_pf(&mut self, addr: *mut u8, len: usize, stats: &mut HandlerStats) -> bool {
        let dst = (addr as usize & !(self.page_size - 1)) as u64;
        for region in self.mem_regions.iter() {
            if region.contains_addr(dst) {
                let copied = self.populate_from_file(region, dst, len, stats);
                if copied {
                    stats.on_demand_pages += len.div_ceil(self.page_size);
                    stats.on_demand_bytes += len;
                }
                return copied;
            }
        }
        panic!("fault address {addr:?} is outside all UFFD mappings");
    }

    fn preload_offsets(&mut self, offsets: &BTreeSet<u64>, stats: &mut HandlerStats) {
        stats.predicted_pages = offsets.len();
        for offset in offsets {
            let aligned = offset - (offset % self.page_size as u64);
            let Some(region) = self.mem_regions.iter().find(|region| region.contains_offset(aligned))
            else {
                stats.skipped_offsets += 1;
                continue;
            };
            let dst = region.base_host_virt_addr + (aligned - region.offset);
            if self.populate_from_file(region, dst, self.page_size, stats) {
                stats.preloaded_pages += 1;
                stats.preloaded_bytes += self.page_size;
            }
        }
        stats.preload_done = true;
    }

    fn populate_from_file(
        &self,
        region: &GuestRegionUffdMapping,
        dst: u64,
        len: usize,
        stats: &mut HandlerStats,
    ) -> bool {
        let offset = dst - region.base_host_virt_addr;
        let src = self.backing_buffer as u64 + region.offset + offset;
        unsafe {
            match self.uffd.copy(src, dst, len as u64) {
                Ok(value) => assert!(value > 0),
                Err(err) if err.raw_os_error() == Some(libc::EAGAIN) => return false,
                Err(err) if err.raw_os_error() == Some(libc::EEXIST) => {
                    stats.eexist_pages += 1;
                }
                Err(err) => panic!("UFFD copy failed: {err:?}"),
            }
        }
        true
    }
}

#[derive(Debug)]
struct RawUffd {
    file: File,
}

impl RawUffd {
    unsafe fn from_raw_fd(fd: RawFd) -> Self {
        Self {
            file: unsafe { File::from_raw_fd(fd) },
        }
    }

    fn as_raw_fd(&self) -> RawFd {
        self.file.as_raw_fd()
    }

    fn read_event(&self) -> std::io::Result<Option<UffdEvent>> {
        let mut buf = [0u8; 32];
        let ret = unsafe { libc::read(self.as_raw_fd(), buf.as_mut_ptr().cast(), buf.len()) };
        if ret == 0 {
            return Ok(None);
        }
        if ret < 0 {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() == Some(libc::EAGAIN) {
                return Ok(None);
            }
            return Err(err);
        }
        match buf[0] {
            UFFD_EVENT_PAGEFAULT => Ok(Some(UffdEvent::Pagefault {
                addr: u64::from_ne_bytes(buf[16..24].try_into().unwrap()),
            })),
            UFFD_EVENT_REMOVE => Ok(Some(UffdEvent::Remove {
                start: u64::from_ne_bytes(buf[8..16].try_into().unwrap()),
                end: u64::from_ne_bytes(buf[16..24].try_into().unwrap()),
            })),
            _ => Ok(Some(UffdEvent::Other)),
        }
    }

    fn unregister(&self, start: u64, len: u64) -> std::io::Result<()> {
        let mut range = UffdioRange { start, len };
        let ret = unsafe { libc::ioctl(self.as_raw_fd(), UFFDIO_UNREGISTER, &mut range) };
        if ret < 0 {
            return Err(std::io::Error::last_os_error());
        }
        Ok(())
    }

    unsafe fn copy(&self, src: u64, dst: u64, len: u64) -> std::io::Result<i64> {
        let mut copy = UffdioCopy {
            dst,
            src,
            len,
            mode: 0,
            copy: 0,
        };
        let ret = unsafe { libc::ioctl(self.as_raw_fd(), UFFDIO_COPY, &mut copy) };
        if ret < 0 {
            return Err(std::io::Error::last_os_error());
        }
        Ok(copy.copy)
    }
}

fn get_mappings_and_file(stream: &UnixStream) -> (String, File) {
    for _ in 0..5 {
        let mut message_buf = vec![0u8; 4096];
        match stream.recv_with_fd(&mut message_buf) {
            Ok((bytes_read, Some(file))) => {
                message_buf.truncate(bytes_read);
                return (String::from_utf8(message_buf).expect("mapping body is not UTF-8"), file);
            }
            Ok((_bytes_read, None)) => {}
            Err(_err) => {}
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    panic!("did not receive UFFD fd and mappings from Firecracker");
}

#[derive(Deserialize)]
struct PageManifest {
    records: Vec<PageRecord>,
}

#[derive(Deserialize)]
struct PageRecord {
    pages: Vec<PageEntry>,
}

#[derive(Deserialize)]
struct PageEntry {
    snapshot_offset: Option<u64>,
}

fn load_offsets(path: &Option<PathBuf>, page_size: usize) -> BTreeSet<u64> {
    let Some(path) = path else {
        return BTreeSet::new();
    };
    let text = std::fs::read_to_string(path).expect("cannot read page manifest");
    let manifest: PageManifest = serde_json::from_str(&text).expect("cannot parse page manifest");
    let mut offsets = BTreeSet::new();
    for record in manifest.records {
        for page in record.pages {
            if let Some(offset) = page.snapshot_offset {
                offsets.insert(offset - (offset % page_size as u64));
            }
        }
    }
    offsets
}

fn write_stats(path: &Option<PathBuf>, stats: &HandlerStats, start: Instant) {
    let Some(path) = path else {
        return;
    };
    let mut snapshot = HandlerStats {
        elapsed_ms: start.elapsed().as_secs_f64() * 1000.0,
        ..HandlerStats::default()
    };
    snapshot.predicted_pages = stats.predicted_pages;
    snapshot.preloaded_pages = stats.preloaded_pages;
    snapshot.preloaded_bytes = stats.preloaded_bytes;
    snapshot.on_demand_faults = stats.on_demand_faults;
    snapshot.on_demand_pages = stats.on_demand_pages;
    snapshot.on_demand_bytes = stats.on_demand_bytes;
    snapshot.remove_events = stats.remove_events;
    snapshot.eexist_pages = stats.eexist_pages;
    snapshot.skipped_offsets = stats.skipped_offsets;
    snapshot.started = stats.started;
    snapshot.preload_done = stats.preload_done;
    snapshot.error = stats.error.clone();

    if let Some(parent) = path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let tmp = path.with_extension("json.tmp");
    let mut file = File::create(&tmp).expect("cannot create stats temp file");
    file.write_all(
        serde_json::to_string_pretty(&snapshot)
            .expect("cannot serialize stats")
            .as_bytes(),
    )
    .expect("cannot write stats");
    file.write_all(b"\n").expect("cannot finish stats");
    std::fs::rename(tmp, path).expect("cannot publish stats");
}

fn poll_uffd(handler: &mut UffdHandler, stats: &mut HandlerStats, stats_path: &Option<PathBuf>, start: Instant) {
    loop {
        let mut pollfd = libc::pollfd {
            fd: handler.uffd.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        let rc = unsafe { libc::poll(&mut pollfd, 1, -1) };
        if rc < 0 {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() == Some(libc::EINTR) {
                continue;
            }
            panic!("poll on UFFD failed: {err}");
        }
        if pollfd.revents & libc::POLLIN == 0 {
            continue;
        }
        while let Some(event) = handler.read_event().expect("failed to read UFFD event") {
            match event {
                UffdEvent::Pagefault { addr } => {
                    stats.on_demand_faults += 1;
                    handler.serve_pf(addr as *mut u8, handler.page_size, stats);
                }
                UffdEvent::Remove { start, end } => {
                    stats.remove_events += 1;
                    handler.unregister_range(start as *mut c_void, end as *mut c_void);
                }
                UffdEvent::Other => panic!("unexpected UFFD event"),
            }
            write_stats(stats_path, stats, start);
        }
    }
}

fn main() {
    let args = Args::parse();
    let start = Instant::now();
    let mut stats = HandlerStats {
        started: true,
        ..HandlerStats::default()
    };

    if args.sock.exists() {
        std::fs::remove_file(&args.sock).expect("cannot remove stale UFFD socket");
    }
    let file = File::open(&args.mem_file).expect("cannot open mem file");
    let backing = BackingMemory::map(&file);
    let listener = UnixListener::bind(&args.sock).expect("cannot bind UFFD socket");
    write_stats(&args.stats, &stats, start);

    let (stream, _) = listener.accept().expect("cannot accept Firecracker UFFD connection");
    let mut handler = UffdHandler::from_stream(&stream, &backing);
    let offsets = load_offsets(&args.page_manifest, handler.page_size);
    handler.preload_offsets(&offsets, &mut stats);
    write_stats(&args.stats, &stats, start);
    poll_uffd(&mut handler, &mut stats, &args.stats, start);
}
