# Apple M1 Ultra / 64GB / 48 GPU cores

**Model:** outlier-lite  
**Backend:** outlier  
**Scenario:** doc-summary (single-shot)  
**GPU wired limit:** 57344 MB  

| Turn | Context | Prefill | Gen | Gen tok/s | Effective tok/s | Total | Output |
|-----:|--------:|--------:|----:|----------:|----------------:|------:|-------:|
| 1 | 425 | 1.69s | 1.30s | 84.1 | **36.5** | 2.99s | 109 |
| 2 | 612 | 1.72s | 0.87s | 96.1 | **32.4** | 2.59s | 84 |
| 3 | 535 | 1.90s | 0.84s | 92.5 | **28.4** | 2.74s | 78 |
| 4 | 524 | 1.77s | 1.25s | 84.6 | **35.0** | 3.03s | 106 |
| 5 | 1,518 | 3.98s | 1.12s | 84.7 | **18.6** | 5.10s | 95 |

**Total prefill:** 11.1s  
**Total generation:** 5.4s  
**Total time:** 16.4s  
**Avg generation tok/s:** 88.4  
**Avg effective tok/s:** 28.7  
