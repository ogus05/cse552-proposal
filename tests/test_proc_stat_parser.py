from firecracker_eval.src.metrics import parse_proc_stat


def test_proc_stat_parser_handles_spaces_and_parentheses_in_comm():
    # pid, comm, state, ppid, pgrp, session, tty_nr, tpgid, flags,
    # minflt=101, cminflt=0, majflt=7, cmajflt=0
    text = "123 (name with ) paren) S 1 2 3 4 5 6 101 0 7 0 0 0"
    faults = parse_proc_stat(text)
    assert faults.minflt == 101
    assert faults.majflt == 7
