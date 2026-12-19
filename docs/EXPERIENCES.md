# EXPERIENCES.md — 6 expériences RTOS sur `src/parking.c`

Chaque expérience indique **exactement** la ou les lignes / `#define` à
modifier dans `src/parking.c`, le **résultat attendu** en console ITM, et
l'**explication RTOS**. Après chaque modification : *Rebuild* puis *Run (F5)*.

---

## Expérience 1 — Taille de la queue : `QUEUE_SIZE` 3 vs 16 (fort trafic)

### Ligne à modifier (l. 17)
```c
#define QUEUE_SIZE        8       /* exp. 1 : essayer 3 puis 16 */
```
→ passer à `3` puis à `16`.

Pour forcer un **fort trafic**, on peut aussi réduire temporairement les délais
des producteurs (facultatif) :
- l. 109 : `osDelay(Rnd(300, 1500));` → `osDelay(Rnd(50, 200));`
- l. 133 : `osDelay(Rnd(500, 2500));` → `osDelay(Rnd(50, 200));`

### Résultat attendu
- **`QUEUE_SIZE = 3`** : la queue se remplit vite, on voit de nombreuses lignes
  `Entree : voiture N PERDUE (queue pleine)` / `Sortie : demande N PERDUE`.
  Le compteur `perdus` grimpe dans les `=== STATS ... perdues=..`.
- **`QUEUE_SIZE = 16`** : beaucoup moins (voire plus) de `PERDUE`, `perdus`
  reste faible, le débit entrées/sorties traitées augmente.

### Explication RTOS
La queue (`osMessageQ`) est un **tampon FIFO** entre producteurs
(`StartEntree`, `StartSortie`) et consommateur (`StartGestion`). Sa capacité =
`QUEUE_SIZE`. Quand elle est pleine, `osMessagePut(..., TIMEOUT_PUT)` bloque le
producteur au plus `TIMEOUT_PUT` (200 ms) puis échoue → incrémentation de
`perdus` sous `hMutexPlaces`. Une queue plus grande **absorbe les rafales**
(amortit la variabilité de trafic) au prix de RAM (`QUEUE_SIZE × 4` octets).

---

## Expérience 2 — Attente du consommateur : `TIMEOUT_GET` 200 / 2000 / 4000 ms

### Ligne à modifier (l. 19)
```c
#define TIMEOUT_GET       2000    /* ms, exp. 2 : 200 / 2000 / 4000 */
```
→ tester `200`, `2000`, `4000`. C'est l'argument de `osMessageGet` (l. 161).

### Résultat attendu
- **`200`** : `Gestion : parking inactif (aucun evenement)` apparaît **très
  souvent** (dès qu'il n'y a pas d'événement pendant 200 ms).
- **`2000`** : message inactif **rare** (seulement aux creux de trafic).
- **`4000`** : quasi **jamais** de message inactif ; `StartGestion` reste
  bloqué plus longtemps dans `osMessageGet`.

### Explication RTOS
`osMessageGet(hQueue, TIMEOUT_GET)` est un **attente bloquante avec timeout**.
- Si un message arrive avant le timeout → `osEventMessage`, traité.
- Sinon → `osEventTimeout` → log "parking inactif".
Un timeout **court** réveille souvent la tache (consommation CPU et logs inutiles) ;
un timeout **long** économise des réveils mais retarde la détection d'inactivité.
C'est le compromis **latence de détection ↔ charge**.

---

## Expérience 3 — Producteurs prioritaires : `PRIO_ENTREE`/`PRIO_SORTIE` > `PRIO_GESTION`

### Lignes à modifier (l. 28–29)
```c
#define PRIO_ENTREE       osPriorityNormal
#define PRIO_SORTIE       osPriorityNormal
```
→ les passer au-dessus de `PRIO_GESTION` (`osPriorityAboveNormal`, l. 26) :
```c
#define PRIO_ENTREE       osPriorityHigh
#define PRIO_SORTIE       osPriorityHigh
```
(avec `PRIO_GESTION` inchangé = `osPriorityAboveNormal`).

### Résultat attendu
Sous fort trafic, les producteurs (priorité haute) **préemptent** `StartGestion`.
La queue se remplit car le consommateur tourne trop peu → explosion des
`PERDUE (queue pleine)`, `perdus` très élevé, et `places libres` reste souvent
inchangé (peu d'entrées réellement traitées).

### Explication RTOS
Ordonnancement **prioritaire préemptif** : une tache de priorité supérieure
préempte immédiatement une tache de priorité inférieure. Si producteurs >
consommateur, le consommateur est **affamé** (starvation) : il ne vide plus la
queue → pertes. **Le consommateur critique doit avoir une priorité ≥ aux
producteurs** dans ce design.

---

## Expérience 4 — Gestion prioritaire : `PRIO_GESTION` > `PRIO_ENTREE`/`PRIO_SORTIE`

### Lignes à modifier (l. 26 et 28–29)
```c
#define PRIO_GESTION      osPriorityAboveNormal   /* l.26 */
#define PRIO_ENTREE       osPriorityNormal        /* l.28 */
#define PRIO_SORTIE       osPriorityNormal        /* l.29 */
```
→ par exemple :
```c
#define PRIO_GESTION      osPriorityHigh
#define PRIO_ENTREE       osPriorityLow
#define PRIO_SORTIE       osPriorityLow
```

### Résultat attendu
`StartGestion` vide la queue dès qu'un message arrive : **très peu ou pas de
`PERDUE`**, `perdus ≈ 0`, les entrées/sorties sont traitées régulièrement,
`places libres` évolue normalement. Les logs `Gestion : ENTREE/SORTIE` dominent.

### Explication RTOS
Le consommateur prioritaire garantit que la ressource critique (tableau
`parking`, `places_libres`) est libérée vite. Les producteurs, plus bas, ne
bloquent pas le traitement. C'est le **bon réglage** pour ce système : la
tâche qui protège la donnée partagée doit être la plus prioritaire.

---

## Expérience 5 — Suppression de `hMutexPlaces` sur `refusees` / `perdus` (race condition)

### Lignes à modifier
`refusees` est incrémenté **dans la section critique** (l. 204) déjà sous
`hMutexPlaces` : retirer le mutex là rend la section non atomique.
Pour `perdus`, retirer le mutex autour de l'incrément :

- l. 116–118 (Entree) :
  ```c
  osMutexWait(hMutexPlaces, osWaitForever);
  perdus++;
  osMutexRelease(hMutexPlaces);
  ```
  → supprimer les deux appels mutex, ne garder que `perdus++;`
- l. 139–141 (Sortie) : idem.
- Pour `refusees` : supprimer le `osMutexWait/Release` de la section critique
  (l. 179 et 227) **uniquement** le temps de l'expérience.

### Résultat attendu
`entrees`, `sorties`, `refusees`, `perdus` deviennent ** incohérents** : la
somme ne correspond plus aux événements réellement loggés ; des mises à jour
sont **perdues** (deux taches lisent-écrivent en même temps). Les `=== STATS ===`
affichent des valeurs fausses/non fiables.

### Explication RTOS
`refusees++` et `perdus++` ne sont **pas atomiques** (lecture-modification-
écriture). Sans `hMutexPlaces`, deux taches (producteurs + gestion) s'entrelacent
→ **race condition** et **perte de mise à jour** (lost update). Le mutex rend la
section critique **atomique** et garantit la cohérence des compteurs partagés.

---

## Expérience 6 — Inversion de priorité et héritage de priorité (`osMutex`)

### Mise en place de l'inversion
Rendre le **gestionnaire** (qui prend `hMutexPlaces`) peu prioritaire et un
**producteur** très prioritaire, puis provoquer une contention sur `hMutexPlaces` :
```c
#define PRIO_GESTION      osPriorityLow
#define PRIO_ENTREE       osPriorityHigh
#define PRIO_SORTIE       osPriorityHigh
```
- `StartGestion` (basse) prend `hMutexPlaces` (l. 179).
- `StartEntree` (haute) veut aussi `hMutexPlaces` (l. 116) → **bloqué**.
- Une tache **moyenne** (ex. `PRIO_BARRIERE = osPriorityNormal`, l. 27) continue
  de tourner et **retarde** `StartGestion` → le producteur haut reste bloqué
  derrière la tache moyenne : c'est l'**inversion de priorité**.

### Résultat attendu (sans héritage)
Blocages/retards anormaux : `StartEntree` attend longtemps, la queue se
remplit, `perdus` augmente alors même que le CPU n'est pas saturé.

### Solution — héritage de priorité via `osMutex`
FreeRTOS (CMSIS-RTOS v1) : `osMutexCreate` crée un mutex **avec héritage de
priorité** (contrairement au sémaphore binaire). Quand `StartEntree` (haute)
bloque sur `hMutexPlaces` détenu par `StartGestion` (basse), `StartGestion`
**hérite temporairement** de la priorité haute, s'exécute, libère le mutex, puis
retrouve sa priorité basse. L'inversion est **bornée** au temps de la section
critique.

Dans le code, conserver `hMutexPlaces` **créé par `osMutexCreate`**
(l. 341) — surtout **ne pas** le remplacer par un `osSemaphoreId`. Pour montrer
le contraste, on peut temporairement remplacer `hMutexPlaces` par un sémaphore
binaire (`osSemaphoreCreate`) : l'inversion **non bornée** réapparaît.

### Explication RTOS
Héritage de priorité : le détenteur d'un mutex emprunte la priorité du
bloqué le plus prioritaire → l'inversion est **transitoire** et limitée à la
section critique. C'est la raison d'utiliser un **mutex** (et non un sémaphore)
pour protéger `places_libres`, `parking[]` et les compteurs.

---

## Tableau récapitulatif

| Exp | Ligne(s) / `#define` | Paramètre | Effet clé |
|-----|----------------------|-----------|-----------|
| 1 | l. 17 `QUEUE_SIZE` | 3 → 16 | pertes (queue pleine) |
| 2 | l. 19 `TIMEOUT_GET` | 200 / 2000 / 4000 | logs "parking inactif" |
| 3 | l. 28–29 `PRIO_ENTREE/SORTIE` | > `PRIO_GESTION` | famine, `perdus` ↑ |
| 4 | l. 26/28/29 `PRIO_GESTION` | > producteurs | `perdus ≈ 0` |
| 5 | l. 116–118, 139–141, 179/227 | retirer `hMutexPlaces` | race condition |
| 6 | l. 26/28/29 + `osMutex` l. 341 | inversion / héritage | priorité bornée |