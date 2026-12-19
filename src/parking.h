/* ============================================================================
 *  parking.h  -  Projet "Parking intelligent" (FreeRTOS / CMSIS-RTOS v1)
 *  Cible : STM32F4 (Keil uVision + simulateur, sortie printf -> ITM)
 *
 *  Ce fichier declare l'unique point d'entree public du module parking.c.
 *  Toutes les autres fonctions de parking.c sont statiques (encapsulation).
 * ==========================================================================*/
#ifndef PARKING_H
#define PARKING_H

#ifdef __cplusplus
extern "C" {
#endif

/* Initialise le noyau RTOS, les objets (queue, mutex, semaphores, timer)
 * et les 6 taches du parking, puis lance le scheduler via osKernelStart()
 * (appele a l'interieur de Parking_Init dans ce projet).
 *
 * A appeler UNE SEULE FOIS, dans USER CODE 2 de main.c. */
void Parking_Init(void);

#ifdef __cplusplus
}
#endif

#endif /* PARKING_H */