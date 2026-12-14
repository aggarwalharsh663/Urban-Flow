Urban Flow - step "save what the model sees" (so Claude can tune the counting rules)

1. Unzip this folder INSIDE   Desktop\Urban Flow Copy\UrbanFlow-SimTraining
   so that these sit next to each other:  data, data_fresh, result, dump_detections.py,
   Dump detections.bat, geometry_sim.json.
   (data_fresh = 30 NEW random junctions the model has never seen.)
2. Double-click "Dump detections.bat". It runs the new model on every frame of 152 test videos (about 45-75 minutes).
3. When it says DONE, send detections.zip (it appears in the same folder) to Claude.
Nothing is changed in the app. Keep the laptop awake while it runs.
