# CoFunc Static Input-Independent Page Prediction

This report excludes request-specific object data such as actual bucket/key contents.
It predicts code/module pages from static module/API hints and records the import closure.

## Summary

- workload: `fn_py_duplicator`
- entry: `execute.handler`
- static modules: `31`
- module code policy: `import_closure`
- max module files: `512`
- module files read: `288`
- module files skipped: `25`
- page records: `288`
- predicted pages: `1682`
- predicted bytes: `5709843`

## Static Module/API Hints

- `boto3`
- `boto3.s3`
- `boto3.s3.transfer`
- `botocore`
- `botocore.auth`
- `botocore.awsrequest`
- `botocore.client`
- `botocore.config`
- `botocore.credentials`
- `botocore.endpoint`
- `botocore.hooks`
- `botocore.httpsession`
- `botocore.loaders`
- `botocore.model`
- `botocore.parsers`
- `botocore.regions`
- `botocore.response`
- `botocore.retryhandler`
- `botocore.serialize`
- `botocore.session`
- `botocore.signers`
- `botocore.utils`
- `botocore.validate`
- `execute`
- `jmespath`
- `s3transfer`
- `s3transfer.download`
- `s3transfer.futures`
- `s3transfer.manager`
- `s3transfer.tasks`
- `s3transfer.utils`

## Excluded Input-Dependent Or Side-Effect Units

- input-dependent: `s3:UNKNOWN`
- output/side-effect: `external:boto3.s3.Client.upload_file`

## Top Records By Bytes

| Unit | Source | Bytes | Pages |
| --- | --- | ---: | ---: |
| `module_code:_decimal` | `/usr/lib/python3.10/lib-dynload/_decimal.cpython-310-x86_64-linux-gnu.so` | 315136 | 77 |
| `module_code:_ssl` | `/usr/lib/python3.10/lib-dynload/_ssl.cpython-310-x86_64-linux-gnu.so` | 198192 | 50 |
| `module_code:botocore.utils` | `/home/ogus05/office/program_analysis/cse552-proposal/.venv/lib/python3.10/site-packages/botocore/utils.py` | 138424 | 35 |
| `module_code:inspect` | `/usr/lib/python3.10/inspect.py` | 124378 | 31 |
| `module_code:botocore.credentials` | `/home/ogus05/office/program_analysis/cse552-proposal/.venv/lib/python3.10/site-packages/botocore/credentials.py` | 101908 | 25 |
| `module_code:urllib.request` | `/usr/lib/python3.10/urllib/request.py` | 101742 | 26 |
| `module_code:zipfile` | `/usr/lib/python3.10/zipfile.py` | 90201 | 23 |
| `module_code:datetime` | `/usr/lib/python3.10/datetime.py` | 88086 | 23 |
| `module_code:subprocess` | `/usr/lib/python3.10/subprocess.py` | 84917 | 21 |
| `module_code:logging` | `/usr/lib/python3.10/logging/__init__.py` | 80232 | 21 |
| `module_code:locale` | `/usr/lib/python3.10/locale.py` | 78128 | 20 |
| `module_code:_hashlib` | `/usr/lib/python3.10/lib-dynload/_hashlib.cpython-310-x86_64-linux-gnu.so` | 75984 | 20 |
| `module_code:html.entities` | `/usr/lib/python3.10/html/entities.py` | 75383 | 19 |
| `module_code:xml.etree.ElementTree` | `/usr/lib/python3.10/xml/etree/ElementTree.py` | 74316 | 20 |
| `module_code:botocore.handlers` | `/home/ogus05/office/program_analysis/cse552-proposal/.venv/lib/python3.10/site-packages/botocore/handlers.py` | 68691 | 18 |
| `module_code:pickle` | `/usr/lib/python3.10/pickle.py` | 64949 | 17 |
| `module_code:dateutil.tz.tz` | `/home/ogus05/office/program_analysis/cse552-proposal/.venv/lib/python3.10/site-packages/dateutil/tz/tz.py` | 62855 | 16 |
| `module_code:botocore.parsers` | `/home/ogus05/office/program_analysis/cse552-proposal/.venv/lib/python3.10/site-packages/botocore/parsers.py` | 60629 | 15 |
| `module_code:ast` | `/usr/lib/python3.10/ast.py` | 59900 | 15 |
| `module_code:dateutil.parser._parser` | `/home/ogus05/office/program_analysis/cse552-proposal/.venv/lib/python3.10/site-packages/dateutil/parser/_parser.py` | 58796 | 15 |
| `module_code:threading` | `/usr/lib/python3.10/threading.py` | 57200 | 15 |
| `module_code:http.client` | `/usr/lib/python3.10/http/client.py` | 56795 | 15 |
| `module_code:dataclasses` | `/usr/lib/python3.10/dataclasses.py` | 56390 | 15 |
| `module_code:botocore.client` | `/home/ogus05/office/program_analysis/cse552-proposal/.venv/lib/python3.10/site-packages/botocore/client.py` | 54779 | 15 |
| `module_code:configparser` | `/usr/lib/python3.10/configparser.py` | 54612 | 14 |

## Note

This is a host-local prediction artifact. To make Firecracker use the same logic, reinstall the updated guest payload into the rootfs and rerun the CoFunc Firecracker evaluation.
