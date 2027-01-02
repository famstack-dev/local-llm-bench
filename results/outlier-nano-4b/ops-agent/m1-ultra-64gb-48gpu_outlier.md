# Apple M1 Ultra / 64GB / 48 GPU cores

**Model:** outlier-nano  
**Backend:** outlier  
**Scenario:** ops-agent (conversation)  
**GPU wired limit:** 57344 MB  

| Turn | Context | Prefill | Gen | Gen tok/s | Effective tok/s | Total | Output |
|-----:|--------:|--------:|----:|----------:|----------------:|------:|-------:|
| 1 | 575 | 1.30s | 2.06s | 107.2 | **65.7** | 3.37s | 221 |
| 2 | 1,007 | 0.89s | 2.25s | 103.8 | **74.5** | 3.14s | 234 |
| 3 | 1,338 | 0.67s | 2.97s | 106.1 | **86.6** | 3.64s | 315 |
| 4 | 1,831 | 3.61s | 1.33s | 109.1 | **29.4** | 4.93s | 145 |
| 5 | 2,213 | 1.18s | 3.07s | 100.0 | **72.3** | 4.25s | 307 |
| 6 | 2,716 | 1.55s | 1.17s | 107.8 | **46.4** | 2.72s | 126 |
| 7 | 2,939 | 0.93s | 1.99s | 100.8 | **68.7** | 2.93s | 201 |
| 8 | 3,310 | 1.29s | 3.20s | 96.8 | **69.1** | 4.49s | 310 |

**Total prefill:** 11.4s  
**Total generation:** 18.1s  
**Total time:** 29.5s  
**Avg generation tok/s:** 103.9  
**Avg effective tok/s:** 63.1  
