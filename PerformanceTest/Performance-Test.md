# Performance Test – Requirements

## Goal
Run a performance test against the **QA Device Lab** backend (FastAPI), on the `/devices` CRUD API.

## Method to Run
- The test is written in **Python 3**.
- It is run from the command line.
- **Backend only.** The script calls the QA Device Lab REST API directly over HTTP (e.g. with `httpx`, already in the project's requirements). No browser, no web UI pages, no UI automation.

## Test Properties
The script takes the following command-line parameters:

| Parameter | Description | Unit | Example |
|-----------|-------------|------|---------|
| `--count` | How many times to send a request to the service | number of requests | `100` |
| `--interval` | Interval (cadence) between one request and the next | milliseconds (ms) | `500` |

### Example usage
```bash
python3 perf_test.py --count 100 --interval 500
```
This sends 100 requests, with 500 ms between each request.

## CRUD Testing

### Approach
1. **Run each method alone first** – Create only, Read only, Update only, Delete only, with the same `--count` and `--interval`. This gives a baseline per method, so any problem in the mixed run can be traced to a specific method.
2. **Then run a mix** of all four methods, in one of two modes:
   - **Lifecycle (chained):** each loop runs Create → Read → Update → Read → Delete → Read on one record. The last Read should return 404. This checks that the data is correct under load and cleans up after itself.
   - **Weighted mix:** records are created before the test starts, then each request picks a method at random by weight (e.g. 70% Read, 15% Create, 10% Update, 5% Delete).

### Additional Parameters

| Parameter | Description | Example |
|-----------|-------------|---------|
| `--url` | Base URL of QA Device Lab | `http://127.0.0.1:8000` |
| `--mode` | `create`, `read`, `update`, `delete`, `lifecycle` or `mix` | `lifecycle` |
| `--mix` | Weights per method, used with `--mode mix` | `read=70,create=15,update=10,delete=5` |
| `--timeout` | Request timeout (ms) | `5000` |
| `--max-in-flight` | Safety cap: most requests allowed to be waiting for a response at the same time. Default 50 Local, 10 Render | `10` |

### Example usage
```bash
# Baseline – Read only
python3 perf_test.py --url http://127.0.0.1:8000 --mode read --count 100 --interval 500

# Full lifecycle
python3 perf_test.py --url http://127.0.0.1:8000 --mode lifecycle --count 100 --interval 200

# Weighted mix
python3 perf_test.py --url http://127.0.0.1:8000 --mode mix --mix read=60,list=10,create=15,update=10,delete=5 --count 2000 --interval 100

# Restore later from the command line (instead of the report button)
python3 perf_test.py --restore ../Reports/performance/<run folder>/snapshot.json
```

### Metrics (reported per method and overall)
- Response time: average, median (p50), p95, p99, min, max
- Error rate, with a breakdown of status codes (2xx / 4xx / 5xx)
- Throughput (requests per second)
- Response validation: status code **and** response body are checked. A fast 200 with wrong or empty data counts as a failure.

### Test Data & Rules
- **Data dependencies:** IDs returned by Create are saved and used by Read / Update / Delete. In `mix` mode, records are created before the test starts.
- **Naming:** all test records use a clear prefix, e.g. `perf_test_<timestamp>`.
- **No automatic cleanup:** test devices stay in the system after the run. The system is put back only through **Restore** (see below).
- **Caching:** Reads are spread across many IDs so cached responses don't make the results look faster than they are.
- **Delete isolation:** in `mix` mode, records used for Delete are kept separate from those used for Read / Update.
- **Interval vs. response time (fixed cadence):** requests are sent **on a fixed schedule**, one every `--interval` ms, **even if earlier requests have not returned yet**. Request *n* is planned for `start + n × interval`. Slow responses therefore overlap, the way real users do, and the service gets the load the test asked for.
  - Each request runs on its own (e.g. `asyncio` tasks or a thread pool) and records its own start time, end time, status and body check.
  - In `lifecycle` mode, a new lifecycle **starts** on every tick. The steps inside one lifecycle (Create → Read → Update → Read → Delete → Read) run in order, because each step needs the result of the one before.
  - If `--max-in-flight` is reached, the request for that tick is **not sent** and is counted as *skipped*. Skipped requests fail the run (the service can't keep up with the cadence).

## Target System – QA Device Lab

### Endpoints under test
| CRUD | Method & path | Who can call it | Notes |
|------|---------------|-----------------|-------|
| Create | `POST /devices` | Admin only | Returns 201. `serial_number` must be unique and match `^[A-Za-z0-9-]{3,50}$` |
| Read (one) | `GET /devices/{id}` | Any logged-in user | Returns 404 for a missing ID |
| Read (list) | `GET /devices?page_size=20` | Any logged-in user | `page_size` max is 100 |
| Update | `PATCH /devices/{id}` | Any logged-in user | Partial update. Unknown fields are rejected (422) |
| Delete | `DELETE /devices/{id}` | Admin only | Only works on a device that was never checked out or booked (BR-9). Otherwise returns 409 |
| Health | `GET /health` | Public | Used for warm-up and for checking the service is up |

### How the test logs in
- Every `/devices` call needs `Authorization: Bearer <token>`.
- The script logs in **once** at the start with `POST /auth/login`, using an **admin** user, and reuses the token for the whole run. All requests, including every `POST /devices`, run as Admin, because Create and Delete are admin only.
- Credentials come from environment variables (`PERF_USER`, `PERF_PASSWORD`) and are never written in the script or in reports.
- Login is **not** part of the CRUD loop. Passwords are hashed with PBKDF2 (200,000 iterations) on purpose, so login is slow by design and would hide the real CRUD numbers.

### Test data rules for this app
- Device names start with `perf_test_` and serials with `PERF-<timestamp>-<n>`, so they are unique and easy to find.
- The lifecycle never checks out or books a test device. If it did, Delete would return 409.
- Send only the fields in the schema. Extra fields return 422.

### System resources
| | Local (dev machine) | Render (live demo) |
|---|---|---|
| URL | `http://127.0.0.1:8000` | `https://qa-device-lab.onrender.com` |
| Server | uvicorn, 1 worker | uvicorn, 1 worker |
| CPU / RAM | Developer laptop | **0.1 CPU / 512 MB** (Free plan) |
| Database | SQLite file (`data/lab.db`) | SQLite file. **Wiped** on every restart, redeploy or spin-down |
| Idle behaviour | Always on | Sleeps after 15 min idle. First request takes up to ~1 min |
| Network | None (localhost) | Israel → Render data center (adds round-trip time to every request) |

What this means for performance:
- **SQLite allows one writer at a time.** Create, Update and Delete queue behind each other, so writes are the first thing to slow down under load.
- **0.1 CPU on Render** is a tenth of one core. CPU-heavy work, like big list pages and login, is much slower there than on a laptop.
- **One worker**, so all requests share a single process.

## Performance Standard – Pass / Fail Criteria

> Set by: Dev / Infrastructure. **Version 1.** These numbers are estimates based on the system resources above, not on measured results. After the first 3 baseline runs, they are reviewed and set to about 1.5× the measured p95, rounded.

### Run rules (a run that breaks these is **invalid**, not failed)
1. **Warm-up:** call `GET /health` until it returns 200 (wait up to 90 s on Render), then send 10 warm-up requests. Warm-up requests are not counted in the results.
2. **Minimum sample:** at least 100 measured requests per method, so p95 means something. For p99, at least 200.
3. **Load limit on Render:** `--interval` ≥ 200 ms (max 5 requests/second) and `--max-in-flight` ≤ 10. It's a shared public demo on 0.1 CPU. Heavier tests run on Local only.
4. **Fixed cadence:** requests are sent on schedule, whether or not earlier ones have returned (see Test Data & Rules).
5. Latency is measured on the client, from sending the request to receiving the full response.

### Response time (warm, fixed cadence)

| Endpoint | Local p95 | Local p99 | Render p95 | Render p99 |
|----------|-----------|-----------|------------|------------|
| `GET /health` | ≤ 20 ms | ≤ 50 ms | ≤ 400 ms | ≤ 800 ms |
| `GET /devices/{id}` | ≤ 50 ms | ≤ 100 ms | ≤ 600 ms | ≤ 1,200 ms |
| `GET /devices?page_size=20` | ≤ 150 ms | ≤ 300 ms | ≤ 1,000 ms | ≤ 2,000 ms |
| `GET /devices?page_size=100` | ≤ 400 ms | ≤ 800 ms | ≤ 2,500 ms | ≤ 4,000 ms |
| `POST /devices` (Create) | ≤ 100 ms | ≤ 200 ms | ≤ 800 ms | ≤ 1,500 ms |
| `PATCH /devices/{id}` (Update) | ≤ 100 ms | ≤ 200 ms | ≤ 800 ms | ≤ 1,500 ms |
| `DELETE /devices/{id}` (Delete) | ≤ 100 ms | ≤ 200 ms | ≤ 800 ms | ≤ 1,500 ms |
| `POST /auth/login` *(reported only, once per run)* | ≤ 500 ms | – | ≤ 3,000 ms | – |

- **No single request** may take longer than the `--timeout` (default **5,000 ms** Local, **10,000 ms** Render). A timeout counts as an error.
- In `mix` and `lifecycle` mode, each method must still meet its own row above. Mixing is not an excuse for slower reads.

### Errors and correctness

| Criterion | Pass if |
|-----------|---------|
| 5xx responses | **0** |
| Unexpected status codes (anything other than the expected 200 / 201 / 404 for the step) | **0** in baseline runs. **≤ 0.5%** of requests in `mix` mode |
| Timeouts | **0** |
| Response body check | **100%** pass. Create returns the sent fields plus an `id`. Read after Update shows the new value. Read after Delete returns 404 |
| Snapshot | Saved before the test starts (reported, not judged). The number of test devices left is reported too |

### Stability (during the run)

| Criterion | Pass if |
|-----------|---------|
| Service restart / crash | None. `GET /health` returns 200 before and after the run. On Render, no restart event in the dashboard during the run (512 MB memory limit) |
| Slow-down over time | p95 of the **last 10%** of requests is no more than **1.5×** p95 of the **first 10%** (catches memory leaks and database growth) |
| Send accuracy | 99% of requests are sent within **20 ms** of their planned time and none later than **100 ms**, and the real send rate is at least **99%** of the target set by `--interval` (e.g. `--interval 200` → at least 4.95 requests/second). If not, the run is **invalid**: the test machine, not the service, fell behind |
| Skipped requests | **0** (no tick was skipped because `--max-in-flight` was reached) |
| In-flight backlog | Requests waiting for a response does not keep growing. The number in flight at the end of the run is no more than **2×** the number at 10% of the run |
| Completed throughput | Responses received per second is at least **95%** of the send rate |

### Verdict
- The run **passes** only if **every** criterion above passes.
- The report lists each criterion with its target, the measured value and PASS / FAIL, then the overall result.
- The script exits with code `0` for PASS, `1` for FAIL and `2` for an INVALID run or a setup error, so it can run in CI later.

## Restore to Initial State

- **Before** the test starts, the script saves a snapshot of every device (`snapshot.json`, all fields and status).
- The test **never cleans up by itself**. Restore runs **only when asked**.
- When the run ends, the script serves the HTML report at `http://127.0.0.1:8765/` and opens it. The report has a **Restore to initial state** button.
- Restore, through the API as Admin:
  1. Deletes every device that is not in the snapshot (the devices the test created).
  2. Changes edited devices back (fields and status) to their snapshot values.
  3. Re-creates snapshot devices that no longer exist. They get a new id. A later restore matches them by serial number.
  4. Reads all devices again and checks they match the snapshot. The result is shown in the report and saved to `restore_result.json`.
- Restore runs once. After it succeeds, the button shows **Restored**. If it fails, the button lets you try again.
- If the report is opened as a file (not through the script's server), the button is turned off and the report shows the command-line restore instead: `python3 perf_test.py --restore <snapshot.json>`.
- Bookings and check-outs are not touched by the test, so restore doesn't change them.
- **Render:** the database is wiped whenever the service restarts, so a snapshot from before a restart can't be restored there.

## Output
Each run writes a folder under `Reports/performance/perf_<mode>_<run id>/` (already ignored by git):

| File | What's in it |
|------|--------------|
| `report.html` | The final report: verdict, every criterion, response times per endpoint, status codes per step (expected vs received, e.g. *Read after delete* expects 404), failed requests, Restore button |
| `results.json` | All measurements, one row per request |
| `snapshot.json` | The devices before the test |
| `restore_result.json` | What restore changed (only after a restore) |

## Known Issues Found
- **Deleted device ids are reused.** SQLite gives the id of a deleted device to the next device that is created. With fixed cadence, lifecycles overlap, so the "Read after Delete" step sometimes gets **200 with a different device** instead of 404. The report names this case. Possible fix in the app: `sqlite_autoincrement=True` on the devices table.
