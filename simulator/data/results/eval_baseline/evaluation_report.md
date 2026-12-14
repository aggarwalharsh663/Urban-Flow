# Urban Flow 4-Mode Experimental Evaluation Report

- **Base Seed**: `2026` (`trials_per_mode=2`)
- **Modes**: fixed, independent_adaptive, coordinated, coordinated_emergency

## Comparison Summary (Mean ± Std)

| Experiment | Mode | Avg Delay (s) | Avg Queue | Max Queue | Stops | Avg Travel (s) | Amb Travel (s) | Cross Delay (s) | Emg Clear (s) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| low_traffic_3j | fixed | 0.30 ± 0.06 | 8.40 ± 0.28 | 12.5 ± 0.7 | 40.5 ± 0.7 | 13.20 ± 0.28 | 15.00 ± 0.00 | 0.10 ± 0.06 | 4.33 ± 0.24 |
| low_traffic_3j | independent_adaptive | 0.29 ± 0.06 | 8.45 ± 0.21 | 13.0 ± 0.0 | 43.5 ± 0.7 | 13.75 ± 0.35 | 15.00 ± 0.00 | 0.10 ± 0.06 | 4.03 ± 0.03 |
| low_traffic_3j | coordinated | 0.30 ± 0.06 | 8.50 ± 0.14 | 13.5 ± 0.7 | 46.5 ± 0.7 | 13.25 ± 0.92 | 15.00 ± 0.00 | 0.10 ± 0.06 | 4.39 ± 0.13 |
| low_traffic_3j | coordinated_emergency | 0.29 ± 0.06 | 8.50 ± 0.14 | 13.5 ± 0.7 | 41.5 ± 0.7 | 13.75 ± 0.35 | 15.00 ± 0.00 | 0.10 ± 0.06 | 3.72 ± 0.00 |
| medium_traffic_3j | fixed | 0.20 ± 0.04 | 8.55 ± 0.35 | 14.0 ± 1.4 | 45.0 ± 0.0 | 13.20 ± 0.28 | 15.00 ± 0.00 | 0.07 ± 0.04 | 4.33 ± 0.24 |
| medium_traffic_3j | independent_adaptive | 0.20 ± 0.05 | 8.70 ± 0.14 | 14.5 ± 0.7 | 51.5 ± 2.1 | 13.75 ± 0.35 | 15.00 ± 0.00 | 0.07 ± 0.04 | 4.03 ± 0.03 |
| medium_traffic_3j | coordinated | 0.20 ± 0.04 | 8.85 ± 0.07 | 15.0 ± 1.4 | 55.0 ± 1.4 | 13.25 ± 0.92 | 15.00 ± 0.00 | 0.07 ± 0.04 | 4.39 ± 0.13 |
| medium_traffic_3j | coordinated_emergency | 0.20 ± 0.05 | 8.80 ± 0.00 | 15.5 ± 0.7 | 50.0 ± 1.4 | 13.75 ± 0.35 | 15.00 ± 0.00 | 0.07 ± 0.04 | 3.72 ± 0.00 |
| heavy_traffic_4j | fixed | 0.20 ± 0.04 | 8.80 ± 0.28 | 15.0 ± 0.0 | 51.0 ± 0.0 | 13.20 ± 0.28 | 15.00 ± 0.00 | 0.06 ± 0.04 | 4.33 ± 0.24 |
| heavy_traffic_4j | independent_adaptive | 0.20 ± 0.05 | 8.85 ± 0.21 | 15.0 ± 0.0 | 54.0 ± 1.4 | 13.75 ± 0.35 | 15.00 ± 0.00 | 0.06 ± 0.04 | 4.03 ± 0.03 |
| heavy_traffic_4j | coordinated | 0.20 ± 0.04 | 8.75 ± 0.07 | 15.5 ± 0.7 | 57.0 ± 0.0 | 13.25 ± 0.92 | 15.00 ± 0.00 | 0.06 ± 0.04 | 4.39 ± 0.13 |
| heavy_traffic_4j | coordinated_emergency | 0.20 ± 0.05 | 8.85 ± 0.21 | 15.5 ± 0.7 | 56.0 ± 5.7 | 13.75 ± 0.35 | 15.00 ± 0.00 | 0.06 ± 0.04 | 3.72 ± 0.00 |
| ambulance_corridor | fixed | 0.17 ± 0.05 | 9.30 ± 0.00 | 16.5 ± 0.7 | 47.5 ± 0.7 | 13.25 ± 1.20 | 15.00 ± 0.00 | 0.08 ± 0.04 | 3.98 ± 0.73 |
| ambulance_corridor | independent_adaptive | 0.17 ± 0.05 | 9.40 ± 0.14 | 16.5 ± 0.7 | 54.0 ± 2.8 | 14.15 ± 0.78 | 15.00 ± 0.00 | 0.08 ± 0.04 | 4.95 ± 0.32 |
| ambulance_corridor | coordinated | 0.17 ± 0.05 | 9.35 ± 0.07 | 15.5 ± 0.7 | 59.0 ± 1.4 | 13.00 ± 0.42 | 15.00 ± 0.00 | 0.07 ± 0.04 | 4.93 ± 0.31 |
| ambulance_corridor | coordinated_emergency | 0.17 ± 0.05 | 9.35 ± 0.07 | 16.0 ± 0.0 | 59.5 ± 3.5 | 13.00 ± 0.42 | 15.00 ± 0.00 | 0.07 ± 0.04 | 3.45 ± 0.24 |

## Cases Where Coordination Performed Worse

- low_traffic_3j: Coordinated mode had higher avg_delay (0.30s) than Independent Adaptive (0.29s).
- medium_traffic_3j: Coordinated mode had higher avg_delay (0.20s) than Independent Adaptive (0.20s).
- heavy_traffic_4j: Coordinated mode had higher avg_delay (0.20s) than Independent Adaptive (0.20s).
