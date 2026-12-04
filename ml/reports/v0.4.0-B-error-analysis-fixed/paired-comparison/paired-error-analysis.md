# Paired FP/FN case analysis – v0.4.0-B

- Experiment run ID: `20261123T051412018264Z`
- Dataset: UNSW-NB15 v2 Validation
- Validation N: 205,941
- Final Test accessed: **No**
- DEC04 / model selection: **blocked**
- Full case-level records: `case-transitions.csv`

## Summary

| Comparison | Seed | B FP/FN | C FP/FN | B wrong → C right | B right → C wrong | Delta total errors |
|---|---:|---:|---:|---:|---:|---:|
| common_threshold_0.50 | 42 | 2787/3 | 2813/4 | 12 | 39 | +27 |
| common_threshold_0.50 | 43 | 2780/9 | 2808/4 | 12 | 35 | +23 |
| common_threshold_0.50 | 44 | 2787/3 | 2812/2 | 12 | 36 | +24 |
| proposed_validation_thresholds | 42 | 2761/5 | 2764/5 | 35 | 38 | +3 |
| proposed_validation_thresholds | 43 | 2757/9 | 2750/8 | 40 | 32 | -8 |
| proposed_validation_thresholds | 44 | 2751/6 | 2764/4 | 27 | 38 | +11 |

## common_threshold_0.50 → seed 42

### Baseline sai → Candidate đúng (12 cases)
`unsw-v1-1-156570` (FP); `unsw-v1-2-532053` (FP); `unsw-v1-4-36412` (FP); `unsw-v1-2-387336` (FP); `unsw-v1-4-24211` (FP); `unsw-v1-3-628128` (FN); `unsw-v1-4-24216` (FP); `unsw-v1-3-95569` (FP); `unsw-v1-4-290251` (FP); `unsw-v1-3-602822` (FP); `unsw-v1-3-466222` (FP); `unsw-v1-3-85500` (FP)
### Baseline đúng → Candidate sai (39 cases)
`unsw-v1-2-537673` (FP); `unsw-v1-2-435465` (FP); `unsw-v1-3-462523` (FP); `unsw-v1-3-353070` (FP); `unsw-v1-1-14033` (FP); `unsw-v1-3-391472` (FN); `unsw-v1-1-25996` (FP); `unsw-v1-4-149588` (FP); `unsw-v1-3-97643` (FP); `unsw-v1-2-531101` (FP); `unsw-v1-3-665470` (FP); `unsw-v1-1-13589` (FP); `unsw-v1-3-681577` (FP); `unsw-v1-3-454771` (FP); `unsw-v1-3-72944` (FP); `unsw-v1-3-589753` (FP); `unsw-v1-4-175961` (FP); `unsw-v1-4-171321` (FP); `unsw-v1-1-30619` (FP); `unsw-v1-4-153959` (FP); `unsw-v1-2-604716` (FP); `unsw-v1-3-69213` (FP); `unsw-v1-3-223824` (FP); `unsw-v1-2-638986` (FP); `unsw-v1-2-607090` (FP); `unsw-v1-1-30708` (FP); `unsw-v1-4-414673` (FP); `unsw-v1-2-427098` (FP); `unsw-v1-3-608096` (FN); `unsw-v1-3-204375` (FP); `unsw-v1-4-147368` (FP); `unsw-v1-3-73420` (FP); `unsw-v1-2-638977` (FP); `unsw-v1-3-632592` (FP); `unsw-v1-4-281337` (FP); `unsw-v1-3-148288` (FP); `unsw-v1-2-427099` (FP); `unsw-v1-3-79245` (FP); `unsw-v1-4-233900` (FP)

## common_threshold_0.50 → seed 43

### Baseline sai → Candidate đúng (12 cases)
`unsw-v1-3-334544` (FN); `unsw-v1-4-236338` (FN); `unsw-v1-3-81719` (FN); `unsw-v1-1-180823` (FP); `unsw-v1-4-167729` (FP); `unsw-v1-3-95569` (FP); `unsw-v1-3-334510` (FN); `unsw-v1-4-253490` (FP); `unsw-v1-3-632592` (FP); `unsw-v1-2-528895` (FP); `unsw-v1-3-335218` (FN); `unsw-v1-4-233900` (FP)
### Baseline đúng → Candidate sai (35 cases)
`unsw-v1-3-470199` (FP); `unsw-v1-2-435465` (FP); `unsw-v1-4-36412` (FP); `unsw-v1-3-97643` (FP); `unsw-v1-3-407953` (FP); `unsw-v1-3-212632` (FP); `unsw-v1-4-153038` (FP); `unsw-v1-3-454771` (FP); `unsw-v1-2-542170` (FP); `unsw-v1-4-153959` (FP); `unsw-v1-1-153969` (FP); `unsw-v1-3-69213` (FP); `unsw-v1-2-639022` (FP); `unsw-v1-2-547147` (FP); `unsw-v1-2-638986` (FP); `unsw-v1-3-426037` (FP); `unsw-v1-4-149885` (FP); `unsw-v1-3-407911` (FP); `unsw-v1-1-154928` (FP); `unsw-v1-4-290251` (FP); `unsw-v1-4-281260` (FP); `unsw-v1-4-413338` (FP); `unsw-v1-4-147793` (FP); `unsw-v1-4-33500` (FP); `unsw-v1-1-147584` (FP); `unsw-v1-2-638924` (FP); `unsw-v1-3-466222` (FP); `unsw-v1-2-439612` (FP); `unsw-v1-2-439181` (FP); `unsw-v1-4-242815` (FP); `unsw-v1-4-149690` (FP); `unsw-v1-2-427099` (FP); `unsw-v1-4-400118` (FP); `unsw-v1-3-695980` (FP); `unsw-v1-3-696015` (FP)

## common_threshold_0.50 → seed 44

### Baseline sai → Candidate đúng (12 cases)
`unsw-v1-1-153943` (FP); `unsw-v1-1-156570` (FP); `unsw-v1-3-42149` (FP); `unsw-v1-3-200355` (FN); `unsw-v1-3-204576` (FP); `unsw-v1-3-348713` (FP); `unsw-v1-4-281725` (FP); `unsw-v1-3-263845` (FP); `unsw-v1-2-435854` (FP); `unsw-v1-2-639125` (FP); `unsw-v1-3-462742` (FP); `unsw-v1-3-204741` (FP)
### Baseline đúng → Candidate sai (36 cases)
`unsw-v1-2-537673` (FP); `unsw-v1-3-177056` (FP); `unsw-v1-4-291627` (FP); `unsw-v1-3-353070` (FP); `unsw-v1-3-454930` (FP); `unsw-v1-2-532053` (FP); `unsw-v1-4-36412` (FP); `unsw-v1-3-97643` (FP); `unsw-v1-2-485543` (FP); `unsw-v1-3-72944` (FP); `unsw-v1-1-153041` (FP); `unsw-v1-1-150813` (FP); `unsw-v1-2-604716` (FP); `unsw-v1-3-151137` (FP); `unsw-v1-4-150309` (FP); `unsw-v1-2-547147` (FP); `unsw-v1-2-638986` (FP); `unsw-v1-1-30708` (FP); `unsw-v1-3-95569` (FP); `unsw-v1-3-142869` (FP); `unsw-v1-1-30800` (FP); `unsw-v1-1-13888` (FP); `unsw-v1-3-73420` (FP); `unsw-v1-3-157514` (FP); `unsw-v1-1-30795` (FP); `unsw-v1-1-35823` (FP); `unsw-v1-3-466222` (FP); `unsw-v1-2-638977` (FP); `unsw-v1-2-439612` (FP); `unsw-v1-4-287767` (FP); `unsw-v1-4-148294` (FP); `unsw-v1-1-161886` (FP); `unsw-v1-3-256836` (FP); `unsw-v1-1-36747` (FP); `unsw-v1-3-98689` (FP); `unsw-v1-2-464552` (FP)

## proposed_validation_thresholds → seed 42

### Baseline sai → Candidate đúng (35 cases)
`unsw-v1-1-156570` (FP); `unsw-v1-2-439497` (FP); `unsw-v1-4-36412` (FP); `unsw-v1-3-212632` (FP); `unsw-v1-4-281176` (FP); `unsw-v1-2-529495` (FP); `unsw-v1-2-427241` (FP); `unsw-v1-3-212862` (FP); `unsw-v1-3-212530` (FP); `unsw-v1-3-464677` (FP); `unsw-v1-4-24211` (FP); `unsw-v1-4-422549` (FP); `unsw-v1-1-153969` (FP); `unsw-v1-3-628128` (FN); `unsw-v1-4-24216` (FP); `unsw-v1-4-281725` (FP); `unsw-v1-4-152536` (FP); `unsw-v1-2-531879` (FP); `unsw-v1-1-160155` (FP); `unsw-v1-2-427191` (FP); `unsw-v1-1-154928` (FP); `unsw-v1-3-602822` (FP); `unsw-v1-3-263845` (FP); `unsw-v1-4-281260` (FP); `unsw-v1-3-462945` (FP); `unsw-v1-4-397656` (FP); `unsw-v1-3-466222` (FP); `unsw-v1-2-439612` (FP); `unsw-v1-3-85500` (FP); `unsw-v1-2-439181` (FP); `unsw-v1-2-528895` (FP); `unsw-v1-4-149690` (FP); `unsw-v1-1-161886` (FP); `unsw-v1-2-537520` (FP); `unsw-v1-4-424115` (FN)
### Baseline đúng → Candidate sai (38 cases)
`unsw-v1-2-537673` (FP); `unsw-v1-3-693555` (FP); `unsw-v1-2-435465` (FP); `unsw-v1-3-462523` (FP); `unsw-v1-1-14033` (FP); `unsw-v1-3-391472` (FN); `unsw-v1-3-217569` (FP); `unsw-v1-3-665470` (FP); `unsw-v1-3-475770` (FP); `unsw-v1-1-13589` (FP); `unsw-v1-3-681577` (FP); `unsw-v1-3-72944` (FP); `unsw-v1-1-149026` (FP); `unsw-v1-1-30649` (FP); `unsw-v1-1-30619` (FP); `unsw-v1-4-153959` (FP); `unsw-v1-3-69213` (FP); `unsw-v1-2-607090` (FP); `unsw-v1-1-30708` (FP); `unsw-v1-4-414673` (FP); `unsw-v1-2-427098` (FP); `unsw-v1-4-281332` (FP); `unsw-v1-2-678550` (FP); `unsw-v1-1-30800` (FP); `unsw-v1-3-204375` (FP); `unsw-v1-4-147368` (FP); `unsw-v1-3-73420` (FP); `unsw-v1-4-147793` (FP); `unsw-v1-1-30795` (FP); `unsw-v1-3-204818` (FP); `unsw-v1-3-204342` (FP); `unsw-v1-4-253120` (FP); `unsw-v1-3-271183` (FN); `unsw-v1-3-403341` (FP); `unsw-v1-4-287767` (FP); `unsw-v1-3-148288` (FP); `unsw-v1-2-462359` (FP); `unsw-v1-3-204819` (FP)

## proposed_validation_thresholds → seed 43

### Baseline sai → Candidate đúng (40 cases)
`unsw-v1-3-93950` (FP); `unsw-v1-3-454930` (FP); `unsw-v1-2-532053` (FP); `unsw-v1-2-485543` (FP); `unsw-v1-4-236338` (FN); `unsw-v1-3-81719` (FN); `unsw-v1-3-454927` (FP); `unsw-v1-3-616143` (FP); `unsw-v1-2-427241` (FP); `unsw-v1-1-13589` (FP); `unsw-v1-1-180823` (FP); `unsw-v1-3-589753` (FP); `unsw-v1-1-149026` (FP); `unsw-v1-1-18136` (FP); `unsw-v1-4-24211` (FP); `unsw-v1-2-604716` (FP); `unsw-v1-3-151137` (FP); `unsw-v1-4-24216` (FP); `unsw-v1-2-639117` (FP); `unsw-v1-3-469887` (FP); `unsw-v1-1-30708` (FP); `unsw-v1-4-281725` (FP); `unsw-v1-2-427191` (FP); `unsw-v1-1-164150` (FP); `unsw-v1-3-610274` (FP); `unsw-v1-1-13888` (FP); `unsw-v1-1-67482` (FP); `unsw-v1-2-639096` (FP); `unsw-v1-3-632592` (FP); `unsw-v1-4-147325` (FP); `unsw-v1-2-639125` (FP); `unsw-v1-3-204342` (FP); `unsw-v1-2-528895` (FP); `unsw-v1-4-168679` (FP); `unsw-v1-3-148288` (FP); `unsw-v1-3-416831` (FP); `unsw-v1-3-335218` (FN); `unsw-v1-3-454914` (FP); `unsw-v1-4-233900` (FP); `unsw-v1-4-291663` (FP)
### Baseline đúng → Candidate sai (32 cases)
`unsw-v1-3-356408` (FP); `unsw-v1-1-110958` (FP); `unsw-v1-2-435465` (FP); `unsw-v1-2-639141` (FP); `unsw-v1-4-169254` (FP); `unsw-v1-1-25996` (FP); `unsw-v1-4-298674` (FP); `unsw-v1-3-217569` (FP); `unsw-v1-4-36412` (FP); `unsw-v1-3-212632` (FP); `unsw-v1-4-36153` (FP); `unsw-v1-2-527164` (FP); `unsw-v1-1-153969` (FP); `unsw-v1-3-157801` (FP); `unsw-v1-2-650386` (FP); `unsw-v1-3-426037` (FP); `unsw-v1-1-154928` (FP); `unsw-v1-4-155445` (FN); `unsw-v1-3-589969` (FP); `unsw-v1-3-697549` (FP); `unsw-v1-4-413338` (FP); `unsw-v1-1-79144` (FP); `unsw-v1-3-697261` (FP); `unsw-v1-4-33500` (FP); `unsw-v1-2-638924` (FP); `unsw-v1-2-439612` (FP); `unsw-v1-4-242815` (FP); `unsw-v1-4-149690` (FP); `unsw-v1-3-101295` (FN); `unsw-v1-4-400118` (FP); `unsw-v1-3-695980` (FP); `unsw-v1-3-696015` (FP)

## proposed_validation_thresholds → seed 44

### Baseline sai → Candidate đúng (27 cases)
`unsw-v1-1-153943` (FP); `unsw-v1-3-353272` (FP); `unsw-v1-4-169254` (FP); `unsw-v1-4-149588` (FP); `unsw-v1-3-454927` (FP); `unsw-v1-4-153038` (FP); `unsw-v1-3-475770` (FP); `unsw-v1-2-436698` (FP); `unsw-v1-3-200355` (FN); `unsw-v1-4-93304` (FP); `unsw-v1-1-153969` (FP); `unsw-v1-2-639117` (FP); `unsw-v1-2-427191` (FP); `unsw-v1-1-154928` (FP); `unsw-v1-3-263845` (FP); `unsw-v1-2-435854` (FP); `unsw-v1-2-439181` (FP); `unsw-v1-4-147325` (FP); `unsw-v1-2-639125` (FP); `unsw-v1-2-690071` (FN); `unsw-v1-4-173609` (FP); `unsw-v1-2-427099` (FP); `unsw-v1-3-462742` (FP); `unsw-v1-3-341399` (FP); `unsw-v1-3-696133` (FP); `unsw-v1-3-79245` (FP); `unsw-v1-2-642802` (FN)
### Baseline đúng → Candidate sai (38 cases)
`unsw-v1-2-537673` (FP); `unsw-v1-3-177056` (FP); `unsw-v1-3-343913` (FP); `unsw-v1-3-462523` (FP); `unsw-v1-3-93950` (FP); `unsw-v1-3-425742` (FP); `unsw-v1-1-25996` (FP); `unsw-v1-2-592472` (FP); `unsw-v1-3-97643` (FP); `unsw-v1-4-160255` (FP); `unsw-v1-4-90976` (FP); `unsw-v1-1-13589` (FP); `unsw-v1-4-171321` (FP); `unsw-v1-4-150309` (FP); `unsw-v1-2-547147` (FP); `unsw-v1-1-30708` (FP); `unsw-v1-3-330628` (FP); `unsw-v1-3-454659` (FP); `unsw-v1-4-290251` (FP); `unsw-v1-1-30800` (FP); `unsw-v1-1-13888` (FP); `unsw-v1-1-160057` (FP); `unsw-v1-3-157514` (FP); `unsw-v1-1-30795` (FP); `unsw-v1-1-35823` (FP); `unsw-v1-2-638977` (FP); `unsw-v1-2-439612` (FP); `unsw-v1-4-287767` (FP); `unsw-v1-4-237439` (FP); `unsw-v1-3-416831` (FP); `unsw-v1-2-638723` (FN); `unsw-v1-3-147797` (FP); `unsw-v1-3-256836` (FP); `unsw-v1-3-204429` (FP); `unsw-v1-1-36747` (FP); `unsw-v1-3-98689` (FP); `unsw-v1-2-464552` (FP); `unsw-v1-1-159236` (FP)

## Interpretation

The common 0.50 threshold is diagnostic only. The 0.55/0.60 pair is a historical Validation proposal, not an approved production operating point.
The three seeds share the same Validation cohort and are not independent cohorts.
A case marked fixed means Baseline was wrong and Candidate was correct; a regressed case means the reverse. The CSV includes both scores, labels, predictions, thresholds, seed and run ID for every changed case.

## Source artifact hashes

- `experiment`: `2a7947755a5e486b7363c0c2a2d44a11e393a2a1a6759cbfa9decdacf875fcf0`
- `validation_ids`: `2b61649ac6b224f884f6f59a89d3c6080d383b1bccfeca6683bbb64fe73941c3`
- `validation_ground_truth`: `ccb66c5060511a4820a5429d14e4472afc49ad77e6084b245ef830c4a378278a`
- `baseline_42_scores`: `bfc3c8924d76705b51bb2b06f514ae2571953c29b1ef4c96c1af2f6a03085000`
- `baseline_42_report`: `a950b88a8c175596a057ed181b19319db6a8ab4e7324d3ec6b385a77149a6e13`
- `baseline_42_manifest.json`: `291eec70d7892ddf4493bc42ba50980305cc713937d40ef78bfbc70635aba420`
- `baseline_42_model.joblib`: `9bb2a0b4fb89d7f0b5b313a01ae69289c6b9493434cf30025ccd1ac6866723bf`
- `baseline_42_preprocessor.joblib`: `e7decb3e36748423b9734510bb854c9498294d86a33ac4353f89b4cda6ada63d`
- `baseline_42_metadata.json`: `bb3ec52ae8bdbdd2abcc13a0715e9aa098c15c11bda917b1d6f91ade19ae4466`
- `baseline_42_training_receipt.json`: `9ba2762da495cb2d6b4a5393bc79023f56fdb59af9492fa3862267d5b0e1985c`
- `baseline_43_scores`: `8c06f21a383e1dc879ccb9f522f77196bc4e6bafbd6c294c663715dccdf45463`
- `baseline_43_report`: `e0606f3a36d2b6c5f1bc102dddd7140d200ac7d8d8870f18411d48f4c70814ee`
- `baseline_43_manifest.json`: `d5f08399d9b4ad38cc4e3c1f5bb370df54b4568dc0c820b7b9f83755197a696c`
- `baseline_43_model.joblib`: `7ef8f25e3374e81bb1c0fbeac5c042ec503b8b707907dcf404f2fe2cb8a82bfb`
- `baseline_43_preprocessor.joblib`: `e7decb3e36748423b9734510bb854c9498294d86a33ac4353f89b4cda6ada63d`
- `baseline_43_metadata.json`: `904d596a8bf0e0b8bb1793c5ea516e5cdfeda88b5ac2feeb85bdd1981dc5c57f`
- `baseline_43_training_receipt.json`: `40a180bcfb6cfa3b72b3ab079b616fb126ff3b0a67c30846714a791e8a9e0af6`
- `baseline_44_scores`: `b79291cdb6c82007699580f94ccf209280f4ae378d00fdf592a249898ba52867`
- `baseline_44_report`: `cbdeb88c7aa1c2014e43e5cbfae551226ff71a9a93a9508de26a025b2a4d19b3`
- `baseline_44_manifest.json`: `77af20048be589057ad20a39acb8f3a4fe61ee9ef4e52e635494585790dd4e0d`
- `baseline_44_model.joblib`: `6d6904e8c00a00f04a0e8baeb2521b6322e03690b4d32dfb6f0355ace576d944`
- `baseline_44_preprocessor.joblib`: `e7decb3e36748423b9734510bb854c9498294d86a33ac4353f89b4cda6ada63d`
- `baseline_44_metadata.json`: `5c3d152411f3b9a4e581063e44f9cf9e72a603824e3afdd4ab16735fe3c8f46b`
- `baseline_44_training_receipt.json`: `b0b56dc217f2d845219dbc333a20ed18ecd09aed0aa72446f97c7507b63f0c02`
- `candidate_42_scores`: `2442b39e4690d60706d0680dfc2b2bb6ea785e4f180178e631e2b2760c746de4`
- `candidate_42_report`: `4b7ab8d8f4c5b6170b3985c26304b108dd3ff9f429d1d8449957ded2e0f85b51`
- `candidate_42_manifest.json`: `5eb69c96a5b113d8098fa8b6badd8e8b3fd51b03f5ab3cba77f2a8eca881edf2`
- `candidate_42_model.joblib`: `9b5b1c6b2e82d03297d69d74a3defcd1e46b8b805e3914b309f77c9fc0fea731`
- `candidate_42_preprocessor.joblib`: `e7decb3e36748423b9734510bb854c9498294d86a33ac4353f89b4cda6ada63d`
- `candidate_42_metadata.json`: `7b13f135c367b1b6372f1a72009b02540b0cb8459cfa755791a55a005c6d7525`
- `candidate_42_training_receipt.json`: `3e96611ae113b37a89824e19fe15428161950cfab7eaaea5c48e65affe3abb68`
- `candidate_43_scores`: `a59bf43329963fa73c5d301cc9f463c9e014dc87f6583fc6e0aff27799d74a82`
- `candidate_43_report`: `1727164130b1b010e68bce199c0670e5b0da3ed48301de356f7efac16731015f`
- `candidate_43_manifest.json`: `4dc2a773b25305151a1895e8057c69cfffdb07954002e28c38981f6e9e379b11`
- `candidate_43_model.joblib`: `1de5e0a0b70a39915e4b0dff104b60df14ec06939fea5fa6ce34f07fe3ca3fc9`
- `candidate_43_preprocessor.joblib`: `e7decb3e36748423b9734510bb854c9498294d86a33ac4353f89b4cda6ada63d`
- `candidate_43_metadata.json`: `06c750921f15bcc21b6e78ab8fd032e884ca4ca1df75bfb5a4cc63293433b2c9`
- `candidate_43_training_receipt.json`: `c836427936b5a5e5e49d2c639d0c02749ddfc7e9ae460b74244304090a3aff73`
- `candidate_44_scores`: `a15db860c66d38d4bd58fbd5ba4419e0f0be42e634a2108c5a8c67092d788d67`
- `candidate_44_report`: `b9e531f3ac23562886fa2fba0aa0fe2def6c1aae0313ae237644265b31279490`
- `candidate_44_manifest.json`: `8c6a7f49dd1e9b40f3a6754d4b3421aa295860e7327d40f276ee8e85dd29b2bf`
- `candidate_44_model.joblib`: `bb6821d145e9e916c3919f8797fb93ab4ae07cda82494ad3eb8115926ee7079a`
- `candidate_44_preprocessor.joblib`: `e7decb3e36748423b9734510bb854c9498294d86a33ac4353f89b4cda6ada63d`
- `candidate_44_metadata.json`: `0feca6b31268f3a86ba051982350981bccaba0aa9313b74f4f15e2ad835e90fa`
- `candidate_44_training_receipt.json`: `bfc1d20f2718396cd78dd876c833b575157f034c0b9b24e80c66b06f3f1ee257`

<!-- SOURCE_CHECKSUM_VERIFICATION:BEGIN -->
## Xác minh nguồn dữ liệu Validation theo canonical v2

Run ID: `20261123T051412018264Z`.

Đã đối chiếu các bản Validation đang được commit với gói canonical UNSW v2. Hai file trong checkout hiện tại có byte và SHA-256 trùng khớp trực tiếp với bản canonical; 205.941 `record_id` (không trùng), thứ tự ID, `label` và `attack_cat` đều khớp. Đã chạy thêm `data.load_dataset.load_split` trên canonical root; số dòng, record ID và nhãn trả về đều khớp với CSV canonical.

Các SHA-256 được ghi cho input của run lịch sử vẫn được giữ nguyên riêng bên dưới. Vì raw bytes tại đúng thời điểm run không còn được lưu trong checkout hiện tại, phép kiểm tra này xác nhận nội dung của bản evidence hiện có so với canonical, nhưng **không khẳng định** chênh lệch hash lịch sử chỉ do CRLF.

| File | SHA-256 input run lịch sử (được ghi nhận) | SHA-256 checkout hiện tại | SHA-256 canonical |
|---|---|---|---|
| validation_ids.csv | `2b61649ac6b224f884f6f59a89d3c6080d383b1bccfeca6683bbb64fe73941c3` | `ddb23566cac37005d2cdf3cf1203e251cbc01aacf9a19c86419867ae2f6f212c` | `ddb23566cac37005d2cdf3cf1203e251cbc01aacf9a19c86419867ae2f6f212c` |
| validation_ground_truth.csv | `ccb66c5060511a4820a5429d14e4472afc49ad77e6084b245ef830c4a378278a` | `f9cf99359b377722cd1c795ac2e82451d7b838737f457ce077c974528b563eee` | `f9cf99359b377722cd1c795ac2e82451d7b838737f457ce077c974528b563eee` |

Canonical split manifest SHA-256: `78773e43e613f64b27c9e4515326aa36f507f9fbe8946dde600f58d59f66b0c3`.

### Case-level evidence

`case-transitions.csv` đã có trong `main` từ merge trước; không tạo bản sao. Artifact P0 gốc có CRLF, 59.171 byte, SHA-256 `b14013b8868720c0bc5916b8d9e2003c8a4eadf590f2a3c47250f32854bd5b4a`. Bản Git checkout dùng LF, 58.814 byte, SHA-256 `7c04bd3fff8edcad2e85908c8a6717f09e14c948bedfb9c0c96fe77556aa4e2c`. Hai bản giống hệt sau chuẩn hóa `CRLF → LF`; 356 dòng dữ liệu parse giống hệt. Khác biệt chỉ ở line ending của artifact này.
<!-- SOURCE_CHECKSUM_VERIFICATION:END -->
## Windows line-ending caveat

The `case-transitions.csv` checksum in the artifacts manifest was computed
from CRLF bytes and differs from the Git-checkout file hash. Do not manually
overwrite the manifest checksum. Recompute it after PR #80 introduces the
repository `.gitattributes` line-ending policy, applying that policy
consistently.
