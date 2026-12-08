# Learning-rate study (simulation)

Made by `scripts/learning_study.py`. Plants: default = rev_g5 estimates with the rotor angle carried between pancakes; laggy = tau 0.6 s, dead 0.2 s, gain 0.85 (config still assumes 0.3/0.13); drifting = gain 0.95 -> 0.8 over the session. True width = measured on the simulator's batter, not through the camera.

## Stage 1: update laws x learning filters

Held-out true width error (RMS, % of target width) after 6 training pancakes; mean over seeds. Untrained: 29.7%. 'vs today' = paired difference from today's learner, same plant and seed (negative = better).

| Method | default | Mean | vs today (wins) | At first check | Start 5 mm | Mid | End 5 mm | Bias | Camera says |
|---|---|---|---|---|---|---|---|---|---|
| fixed_0.7/today | 23.4 | **23.4** | +0.0 (0/1) | 27.8 | 51.0 | 19.1 | 25.9 | -12.9 | 20.0 |
| decay/today | 23.6 | **23.6** | +0.2 (0/1) | 27.8 | 50.5 | 19.7 | 24.8 | -13.8 | 20.0 |
| fixed_0.7/reachable | 23.6 | **23.6** | +0.2 (0/1) | 27.8 | 50.9 | 19.4 | 27.2 | -12.6 | 20.6 |
| rls/reachable | 23.9 | **23.9** | +0.5 (0/1) | 27.0 | 54.0 | 19.4 | 25.3 | -13.6 | 19.9 |
| decay/reachable | 24.2 | **24.2** | +0.8 (0/1) | 27.8 | 52.1 | 19.9 | 26.0 | -13.7 | 20.5 |
| kalman/today | 24.4 | **24.4** | +1.0 (0/1) | 27.0 | 54.0 | 20.0 | 26.9 | -14.4 | 19.7 |
| kalman/reachable | 24.4 | **24.4** | +1.0 (0/1) | 26.9 | 54.4 | 19.8 | 26.9 | -13.7 | 20.3 |
| rls_forget/reachable | 24.6 | **24.6** | +1.2 (0/1) | 26.9 | 55.3 | 19.8 | 26.3 | -13.5 | 20.4 |
| rls_forget/today | 24.8 | **24.8** | +1.5 (0/1) | 27.1 | 54.2 | 20.5 | 28.2 | -15.0 | 20.0 |
| rls/today | 25.4 | **25.4** | +2.0 (0/1) | 27.2 | 53.3 | 21.4 | 25.9 | -16.1 | 20.1 |
| fixed_0.3/today | 27.0 | **27.0** | +3.6 (0/1) | 27.8 | 56.9 | 23.1 | 26.8 | -18.0 | 21.2 |
| fixed_0.3/reachable | 27.0 | **27.0** | +3.6 (0/1) | 27.9 | 56.3 | 23.2 | 27.0 | -17.9 | 21.5 |


