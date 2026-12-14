# Performance Test – Requirements

## Goal
Run a performance test against a backend (BE) service.

## Method to Run
- The test is written in **Python 3**.
- It is run from the command line.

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
