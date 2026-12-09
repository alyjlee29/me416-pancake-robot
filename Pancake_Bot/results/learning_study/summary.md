# Learning-rate study (simulation)

Made by `scripts/learning_study.py`. Plants: default = rev_g5 estimates with the rotor angle carried between pancakes; laggy = tau 0.6 s, dead 0.2 s, gain 0.85 (config still assumes 0.3/0.13); drifting = gain 0.95 -> 0.8 over the session. True width = measured on the simulator's batter, not through the camera.

## Stage 1: update laws x learning filters

Held-out true width error (RMS, % of target width) after 18 training pancakes; mean over seeds. Untrained: 29.5%. 'vs today' = paired difference from today's learner, same plant and seed (negative = better).

| Method | default | laggy | drifting | Mean | vs today (wins) | At first check | Start 5 mm | Mid | End 5 mm | Bias | Camera says |
|---|---|---|---|---|---|---|---|---|---|---|---|
| rls_forget/today | 24.6 | 26.1 | 28.6 | **26.4** | -0.1 (5/9) | 26.1 | 55.4 | 22.0 | 28.1 | -16.1 | 21.7 |
| fixed_0.7/today | 26.4 | 26.1 | 26.9 | **26.5** | +0.0 (0/9) | 27.0 | 55.6 | 22.3 | 27.3 | -15.5 | 22.1 |
| decay/today | 25.1 | 26.5 | 28.2 | **26.6** | +0.1 (4/9) | 27.2 | 56.3 | 22.2 | 27.1 | -16.6 | 21.8 |
| fixed_0.7/reachable | 24.7 | 26.8 | 28.5 | **26.6** | +0.2 (3/9) | 26.9 | 55.8 | 22.3 | 27.5 | -15.7 | 22.6 |
| decay/reachable | 24.9 | 26.7 | 28.4 | **26.6** | +0.2 (3/9) | 27.2 | 55.5 | 22.4 | 27.0 | -15.8 | 22.2 |
| kalman/reachable | 24.5 | 27.4 | 28.5 | **26.8** | +0.3 (4/9) | 26.7 | 56.1 | 22.5 | 27.2 | -16.7 | 22.1 |
| rls/reachable | 24.7 | 26.9 | 28.8 | **26.8** | +0.3 (4/9) | 26.8 | 56.1 | 22.5 | 27.7 | -16.4 | 22.1 |
| rls_forget/reachable | 25.5 | 27.3 | 28.2 | **27.0** | +0.5 (4/9) | 26.6 | 57.5 | 22.5 | 27.2 | -16.3 | 22.1 |
| kalman/today | 24.9 | 26.8 | 29.8 | **27.2** | +0.7 (3/9) | 26.2 | 56.9 | 22.9 | 27.7 | -17.2 | 22.3 |
| fixed_0.3/reachable | 25.5 | 27.7 | 28.8 | **27.3** | +0.9 (2/9) | 28.3 | 57.6 | 23.0 | 28.0 | -17.8 | 22.3 |
| rls/today | 25.2 | 27.4 | 29.5 | **27.3** | +0.9 (2/9) | 26.3 | 58.6 | 22.9 | 28.3 | -17.2 | 22.2 |
| fixed_0.3/today | 25.3 | 28.0 | 29.3 | **27.5** | +1.0 (2/9) | 28.1 | 57.0 | 23.3 | 27.8 | -17.7 | 22.3 |

## Stage 2: shared machine model, sysid warm start, camera width calibration

Held-out true width error (RMS, % of target width) after 18 training pancakes; mean over seeds. Untrained: 29.5%. 'vs today' = paired difference from today's learner, same plant and seed (negative = better).

| Method | default | laggy | drifting | Mean | vs today (wins) | At first check | Start 5 mm | Mid | End 5 mm | Bias | Camera says |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fixed_0.7/today/shared/warm/camcal | 22.9 | 25.8 | 22.5 | **23.7** | -2.7 (8/9) | 25.4 | 50.5 | 18.6 | 31.6 | -1.8 | 24.5 |
| rls_forget/today/shared/warm/camcal | 24.0 | 26.1 | 23.0 | **24.3** | -2.1 (6/9) | 24.5 | 51.9 | 19.0 | 32.0 | -3.3 | 24.7 |
| fixed_0.7/today/shared | 23.2 | 26.0 | 25.1 | **24.8** | -1.7 (7/9) | 25.4 | 54.5 | 20.0 | 27.5 | -10.6 | 22.3 |
| fixed_0.7/today/camcal | 24.3 | 25.8 | 24.3 | **24.8** | -1.7 (7/9) | 25.4 | 54.7 | 20.0 | 28.4 | -4.9 | 24.0 |
| fixed_0.7/today/shared/warm | 24.2 | 27.0 | 23.5 | **24.9** | -1.6 (6/9) | 24.8 | 53.3 | 20.2 | 28.8 | -10.8 | 22.4 |
| rls_forget/today/camcal | 24.2 | 26.3 | 24.9 | **25.1** | -1.4 (6/9) | 24.4 | 55.9 | 20.3 | 27.3 | -7.5 | 23.6 |
| rls_forget/today/shared/warm | 23.7 | 26.6 | 26.7 | **25.7** | -0.8 (5/9) | 25.5 | 55.8 | 21.0 | 27.7 | -13.8 | 21.7 |
| rls_forget/today | 24.6 | 26.1 | 28.6 | **26.4** | -0.1 (5/9) | 26.1 | 55.4 | 22.0 | 28.1 | -16.1 | 21.7 |
| fixed_0.7/today | 26.4 | 26.1 | 26.9 | **26.5** | +0.0 (0/9) | 27.0 | 55.6 | 22.3 | 27.3 | -15.5 | 22.1 |
| rls_forget/today/shared | 25.1 | 26.5 | 28.2 | **26.6** | +0.1 (3/9) | 25.8 | 56.1 | 22.1 | 28.2 | -15.5 | 22.2 |

## Repeat mode (one logo drawn again and again)

True width error (RMS %) on pancake 1 -> mean of the last 3; camera's view in brackets. On the perfect dispenser any change is the learner chasing measurement artifacts.

| Variant | default | perfect | rotor_reset |
|---|---|---|---|
| L0.6 (today) | 28.5 -> **23.8** (23.3 -> 21.1) | 14.9 -> **17.4** (16.4 -> 15.3) | 26.9 -> **16.0** (23.2 -> 11.9) |
| L0.3 | 28.5 -> **21.3** (23.3 -> 18.6) | 14.9 -> **16.7** (16.4 -> 15.3) | 26.9 -> **18.3** (23.2 -> 13.6) |
| decay | 28.5 -> **21.2** (23.3 -> 18.0) | 14.9 -> **16.7** (16.4 -> 15.1) | 26.9 -> **18.8** (23.2 -> 13.9) |
| lead tau+dead | 28.5 -> **24.4** (23.3 -> 21.4) | 14.9 -> **20.2** (16.4 -> 18.8) | 26.9 -> **16.9** (23.2 -> 13.0) |

## Stage 3: the production code (shared model, warm start, camera bias, pump lead)

Held-out true width error (RMS, % of target width) after 18 training pancakes; mean over seeds. Untrained: 29.5%. 'vs today' = paired difference from today's learner, same plant and seed (negative = better).

| Method | default | laggy | drifting | Mean | vs today (wins) | At first check | Start 5 mm | Mid | End 5 mm | Bias | Camera says |
|---|---|---|---|---|---|---|---|---|---|---|---|
| new/lead/sysidcal | 20.2 | 19.1 | 21.3 | **20.2** | -6.3 (9/9) | 22.0 | 33.1 | 18.2 | 22.9 | -3.2 | 20.7 |
| new/lead/cal | 21.3 | 21.1 | 19.9 | **20.8** | -5.7 (9/9) | 21.5 | 31.7 | 18.9 | 24.6 | -1.1 | 21.1 |
| fixed_0.7/today/shared/warm/camcal | 22.9 | 25.8 | 22.5 | **23.7** | -2.7 (8/9) | 25.4 | 50.5 | 18.6 | 31.6 | -1.8 | 24.5 |
| new/nolead/cal | 24.4 | 25.7 | 24.1 | **24.7** | -1.8 (7/9) | 24.6 | 51.7 | 19.7 | 32.8 | -2.2 | 24.9 |
| fixed_0.7/today | 26.4 | 26.1 | 26.9 | **26.5** | +0.0 (0/9) | 27.0 | 55.6 | 22.3 | 27.3 | -15.5 | 22.1 |

The caliper procedure (step test against the simulator's batter) measured a camera bias of 0.33 mm (range 0.19-0.47); the untrained designs say 0.35 mm.
