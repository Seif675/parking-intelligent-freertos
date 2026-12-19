# Smart Parking — FreeRTOS on STM32F4

[Français](README.md) | **English**

![FreeRTOS](https://img.shields.io/badge/FreeRTOS-CMSIS--RTOS_v1-5AA02C?style=flat&logo=freertos&logoColor=white)
![STM32](https://img.shields.io/badge/STM32F407-Cortex--M4-03234B?style=flat&logo=stmicroelectronics&logoColor=white)
![C](https://img.shields.io/badge/C-A8B9CC?style=flat&logo=c&logoColor=black)
![Keil](https://img.shields.io/badge/Keil-µVision-0091BD?style=flat&logo=arm&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![Qt](https://img.shields.io/badge/PyQt5-Qt_Designer-41CD52?style=flat&logo=qt&logoColor=white)

**A car park run in real time by 6 FreeRTOS tasks: entries, exits, barrier, alarm, VIP and pricing.**
**Plus an interface that shows what an RTOS usually hides: the queue, the active tasks and the mutex.**

![Demo](docs/demo.gif)

Mini-project for the *Multitasking design* module (2nd year of engineering, Embedded Systems and IoT, ISIMG Gabès, Tunisia).
Full video in French (2 min 49): [docs/demo.mp4](docs/demo.mp4) · Report in French: [docs/Rapport_Parking_RTOS.pdf](docs/Rapport_Parking_RTOS.pdf)

## Innovation

- **Seeing multitasking.** The Qt interface replays the 6 tasks and shows the queue filling up, the task holding the mutex, the barrier and the alarm, live.
- **Two sources, one screen.** The interface shows a Python simulation, or replays the text trace of the C program copied from Keil.
- **One event = one 32-bit word.** Type, VIP flag, car number and time fit in a single queue message: no allocation, no structure copy.
- **One reserved VIP space** beyond the 10 normal ones: a VIP can still enter when the car park is full.
- **6 reproducible experiments** (queue too small, starvation, race condition, priority inversion…): [docs/EXPERIENCES.md](docs/EXPERIENCES.md) (French).

**Measured in the Keil simulator** after about 31 simulated minutes: 1279 entries, 1270 exits, 837 refusals (car park full) and **0 lost messages** ([capture](docs/captures/07_Keil_Simulation_Console_2.jpg)).

## Architecture

```mermaid
flowchart LR
  E["Entree (entry)<br/>Normal"] -->|osMessagePut| Q[("hQueue<br/>8 messages")]
  S["Sortie (exit)<br/>Normal"] -->|osMessagePut| Q
  Q -->|osMessageGet| G["Gestion (manager)<br/>AboveNormal"]
  G -->|hMutexPlaces| P[("spaces, counters")]
  G -->|hSemBarriere| B["Barriere (barrier)<br/>Normal"]
  G -->|hSemAlarme| A["Alarme (alarm)<br/>Realtime"]
  T["10 s timer"] -->|hSemStats| F["Affichage (display)<br/>BelowNormal"]
  F -->|hMutexPlaces| P
```

| Object | Role |
|---|---|
| `hQueue` | entry / exit events, two producers and one consumer |
| `hMutexPlaces` | protects spaces and counters (with priority inheritance) |
| `hMutexAff` | keeps trace lines from mixing |
| 3 semaphores | barrier, alarm, statistics |
| `hTimer` | statistics every 10 s |

![Message format](docs/img/format_message.png)

| Car park full | Queue full (`QUEUE_SIZE = 3`) |
|---|---|
| ![Simulation](docs/captures/08_Interface_Qt_Simulation.png) | ![Queue full](docs/captures/09_Interface_Qt_File_pleine.png) |

## Run it

**Interface only (no board needed)**

```bash
cd interface
pip install PyQt5
python parking_gui.py
```

Try this: set `QUEUE_SIZE` to 3, then click *Rafale de 10 voitures* (burst of 10 cars).

**C program in the Keil simulator**: open `Keil_Parking/MDK-ARM/Parking.uvprojx`, build, start the debugger, then open *View > Serial Windows > Debug (printf) Viewer*.

**STM32CubeIDE**: *File > Import > Existing Projects into Workspace*, then select `CubeIDE_Parking`.

## Contents

| Folder | Contents |
|---|---|
| `src/` | the core of the application: `parking.c`, `parking.h` |
| `interface/` | PyQt5 supervision: simulation and trace replay |
| `CubeIDE_Parking/` | STM32CubeIDE project (STM32F407) |
| `Keil_Parking/` | Keil µVision project for the simulator (STM32F401) |
| `docs/` | report, experiments, diagrams, captures, video |

The HAL / CMSIS drivers (STMicroelectronics, Arm) and the FreeRTOS kernel keep their own licences.

## Limitations

- Cars are simulated: no physical sensor or barrier yet.
- The program was validated in the Keil simulator, not on a real installation.
- Python has no real-time priorities: the exact scheduling remains that of FreeRTOS.
- `interface/exemple_log_keil.txt` is an illustrative example, to be replaced with your own trace.

**Possible next steps:** sensors and GPIO interrupts, RFID badge for VIPs, CMSIS-RTOS v2.

## Author

**Seif El Islam Elanes** — [@Seif675](https://github.com/Seif675)
