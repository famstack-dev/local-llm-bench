# Apple M1 Ultra / 64GB / 48 GPU cores

**Model:** outlier-nano  
**Backend:** outlier  
**Scenario:** doc-summary (single-shot)  
**GPU wired limit:** 57344 MB  

| Turn | Context | Prefill | Gen | Gen tok/s | Effective tok/s | Total | Output |
|-----:|--------:|--------:|----:|----------:|----------------:|------:|-------:|
| 1 | 425 | 1.08s | 0.80s | 128.1 | **54.5** | 1.87s | 102 |
| 2 | 612 | 1.08s | 0.61s | 140.3 | **50.4** | 1.69s | 85 |
| 3 | 535 | 1.13s | 0.69s | 130.0 | **49.1** | 1.81s | 89 |
| 4 | 524 | 1.09s | 0.93s | 121.9 | **56.1** | 2.01s | 113 |
| 5 | 1,518 | 2.26s | 1.01s | 107.4 | **33.1** | 3.26s | 108 |

**Total prefill:** 6.6s  
**Total generation:** 4.0s  
**Total time:** 10.6s  
**Avg generation tok/s:** 125.5  
**Avg effective tok/s:** 46.7  
