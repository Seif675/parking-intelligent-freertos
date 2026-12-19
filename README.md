# Parking intelligent — FreeRTOS sur STM32F4

**Français** | [English](README_EN.md)

![FreeRTOS](https://img.shields.io/badge/FreeRTOS-CMSIS--RTOS_v1-5AA02C?style=flat&logo=freertos&logoColor=white)
![STM32](https://img.shields.io/badge/STM32F407-Cortex--M4-03234B?style=flat&logo=stmicroelectronics&logoColor=white)
![C](https://img.shields.io/badge/C-A8B9CC?style=flat&logo=c&logoColor=black)
![Keil](https://img.shields.io/badge/Keil-µVision-0091BD?style=flat&logo=arm&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![Qt](https://img.shields.io/badge/PyQt5-Qt_Designer-41CD52?style=flat&logo=qt&logoColor=white)

**Un parking géré en temps réel par 6 tâches FreeRTOS : entrées, sorties, barrière, alarme, VIP et tarif.**
**Et une interface qui rend visible ce qu'un RTOS cache d'habitude : la file, les tâches actives et le mutex.**

![Démonstration](docs/demo.gif)

Mini-projet du module *Conception multitâche* (FISE 2A, Systèmes embarqués et IoT, ISIMG Gabès).
Vidéo complète (2 min 49) : [docs/demo.mp4](docs/demo.mp4) · Rapport : [docs/Rapport_Parking_RTOS.pdf](docs/Rapport_Parking_RTOS.pdf)

## Innovation

- **Voir le multitâche.** L'interface Qt rejoue les 6 tâches et montre en direct la file se remplir, la tâche qui tient le mutex, la barrière et l'alarme.
- **Deux sources, un seul écran.** L'interface affiche une simulation Python, ou rejoue la trace texte du programme C copiée depuis Keil.
- **Un événement = un mot de 32 bits.** Type, VIP, numéro de voiture et heure tiennent dans un seul message de la file : ni allocation, ni copie de structure.
- **Une place VIP réservée** au-delà des 10 places normales : un VIP entre encore quand le parking est complet.
- **6 expériences reproductibles** (file trop petite, famine, course critique, inversion de priorité…) : [docs/EXPERIENCES.md](docs/EXPERIENCES.md).

**Mesure dans le simulateur Keil** après environ 31 minutes simulées : 1279 entrées, 1270 sorties, 837 refus (parking plein) et **0 message perdu** ([capture](docs/captures/07_Keil_Simulation_Console_2.jpg)).

## Architecture

```mermaid
flowchart LR
  E["Entree<br/>Normal"] -->|osMessagePut| Q[("hQueue<br/>8 messages")]
  S["Sortie<br/>Normal"] -->|osMessagePut| Q
  Q -->|osMessageGet| G["Gestion<br/>AboveNormal"]
  G -->|hMutexPlaces| P[("places, compteurs")]
  G -->|hSemBarriere| B["Barriere<br/>Normal"]
  G -->|hSemAlarme| A["Alarme<br/>Realtime"]
  T["Timer 10 s"] -->|hSemStats| F["Affichage<br/>BelowNormal"]
  F -->|hMutexPlaces| P
```

| Objet | Rôle |
|---|---|
| `hQueue` | événements entrée / sortie, deux producteurs et un consommateur |
| `hMutexPlaces` | protège les places et les compteurs (avec héritage de priorité) |
| `hMutexAff` | empêche les lignes de trace de se mélanger |
| 3 sémaphores | barrière, alarme, statistiques |
| `hTimer` | statistiques toutes les 10 s |

![Format du message](docs/img/format_message.png)

| Parking complet | File pleine (`QUEUE_SIZE = 3`) |
|---|---|
| ![Simulation](docs/captures/08_Interface_Qt_Simulation.png) | ![File pleine](docs/captures/09_Interface_Qt_File_pleine.png) |

## Lancer le projet

**Interface seule (sans carte)**

```bash
cd interface
pip install PyQt5
python parking_gui.py
```

À essayer : mettre `QUEUE_SIZE` à 3 puis cliquer sur *Rafale de 10 voitures*.

**Programme C dans le simulateur Keil** : ouvrir `Keil_Parking/MDK-ARM/Parking.uvprojx`, compiler, lancer le débogueur, puis ouvrir *View > Serial Windows > Debug (printf) Viewer*.

**STM32CubeIDE** : *File > Import > Existing Projects into Workspace*, puis choisir `CubeIDE_Parking`.

## Contenu

| Dossier | Contenu |
|---|---|
| `src/` | le cœur de l'application : `parking.c`, `parking.h` |
| `interface/` | supervision PyQt5 : simulation et lecture de trace |
| `CubeIDE_Parking/` | projet STM32CubeIDE (STM32F407) |
| `Keil_Parking/` | projet Keil µVision pour le simulateur (STM32F401) |
| `docs/` | rapport, expériences, schémas, captures, vidéo |

Les pilotes HAL / CMSIS (STMicroelectronics, Arm) et le noyau FreeRTOS gardent leurs propres licences.

## Limites

- Les voitures sont simulées : pas encore de capteur ni de barrière physique.
- Le programme a été validé dans le simulateur Keil, pas sur une installation réelle.
- Python n'a pas de priorités temps réel : l'ordonnancement exact reste celui de FreeRTOS.
- `interface/exemple_log_keil.txt` est un exemple illustratif, à remplacer par votre propre trace.

**Suite possible :** capteurs et interruptions GPIO, badge RFID pour les VIP, CMSIS-RTOS v2.

## Auteur

**Seif El Islam Elanes** — [@Seif675](https://github.com/Seif675)
