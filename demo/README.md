# The live demo

One window that shows the real cluster catching miners, or plays back a recorded run.

## Start it

| How | What to do |
|---|---|
| Double-click | `demo\CryptojackDemo.exe` |
| VS Code | Open the project folder (`ml-detection` on the original laptop) and press **Ctrl+Shift+B**, which runs "Demo: live". **Terminal > Run Task** has the others |
| Inside a VS Code tab | Run the task "Demo: inside VS Code" and Ctrl+click the address it prints |
| Terminal | `python demo/app.py`, with `--live`, `--replay`, `--no-window` or `--stop` |

Start it a few minutes before the audience arrives. Choose **Live demo** and wait for the four check marks.
Closing the window removes the demo pods, and stops the cluster if the demo started it.

## The script

| | Do | They see | Say |
|---|---|---|---|
| 1 | Press **Start honest programs** | Four green pods. The model checks the busy video encoder | "One pod uses all its CPU, and that is fine." |
| 2 | Wait for "does not look like a miner", then press **Launch miners** | Two miners arrive | "One hides its name." |
| 3 | | `xmrig` goes grey within seconds | "The rules know its name and options." |
| 4 | Point at the coins | `report-sync` earns answers at the fake pool | "No rule sees this one." |
| 5 | Wait two to three minutes | The model watches it for 60 s, then shows six scores | "It judges what a program does, not its name." |
| 6 | | `report-sync` turns amber and its CPU drops | "Slowed, and it can open no new connections. Not deleted: the model can be wrong." |
| 7 | Press **Remove** on its card | It goes grey and the coins stop | "A person makes the last decision." |

Waiting for step 2 matters: the model looks at one pod at a time, and does not look at the same busy pod
again for ten minutes. If the miners start while it is still busy with the video encoder, they wait longer.

**Launch one that gets away** starts a miner behind a busier honest program. Neither level catches it.
Use it when someone asks what the system cannot do.

## If something goes wrong

| What | Do |
|---|---|
| A check mark turns into a cross | Press **Try again**, or **Play the recorded run** |
| The verdict takes long | Keep talking; four minutes is unusual but possible. Or **Leave**, then **Recorded run** |
| The model does not flag `report-sync` | Say so: it judges the behaviour of one minute. It looks again after ten minutes |
| Windows warns about the `.exe` | It is not signed. Use VS Code instead |
| Pods or the cluster are left behind | Run the task "Demo: stop" |

## What is real

In the live demo everything is: the pods, the alerts, the scores and the CPU readings, which come from the
cluster's own counters once a second. The miners are real XMRig with a small CPU limit, no way out to the
internet, and a fake pool that pays nothing. The six scores arrive together when the minute is over.
A connection that was already open stays open after the verdict, so a slowed miner may still deliver an answer or two.
A recorded run says so at the top of the window, and also when it is played faster.

The live demo works only on a laptop set up like this one. The `.exe` alone plays the recorded run on other
Windows computers.

## Files

| File | |
|---|---|
| `app.py` | the program: starts the cluster, collects events, serves the window |
| `index.html` | the window |
| `cluster.sh` | the fixed list of things the program may do in Ubuntu |
| `pods/`, `../k8s/demo.yaml` | the pods, and the sealed namespace they run in |
| `recorded-run.jsonl` | the recorded run. Every live run is saved in `runs/`; copy one here to replace it |
| `build.ps1` | builds the `.exe` |
| `tests/` | `test_app.py` needs no cluster, `check_cluster.py` checks the pods, `rehearse.py` gives the demo by itself |
