# K4 words for user (ccfffcd33)
1. "The General 2D model links 2-D images only, so a whole volume is linked in 3-D with the Cell Tracking Challenge model." (Analyze under Model + run log, when general_2d chosen)
2. "A whole volume is linked in 3-D with the Cell Tracking Challenge model." (same, ctc chosen)
3. "The General 2D model links 2-D images only and cannot link a whole volume." (guard, normally unreachable)
4. "the tracking self-test has no 3-D case; run Bootstrap" (launch note reason)
Open: ctc receives voxel coords without Z-step scaling (no scale arg on track()); Z-separation test not run -> add as a case to the GPU measurements tool (M6) so the user can run it from the app.
