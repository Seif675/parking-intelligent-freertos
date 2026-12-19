/* ============================================================================
 *  parking.c  -  Projet "Parking intelligent" (FreeRTOS / CMSIS-RTOS v1)
 *  Cible : STM32F4 (Keil uVision, simulateur), sortie via printf -> ITM
 *
 *  Utilisation : ajouter ce fichier au projet Keil, puis dans main.c :
 *     - dans USER CODE 0 : extern void Parking_Init(void);
 *     - dans USER CODE 2 : Parking_Init();
 * ==========================================================================*/
#include <stdio.h>
#include <stdlib.h>
#include "main.h"
#include "cmsis_os.h"

/* ------------------------- PARAMETRES (modifiables) ----------------------- */
#define MAX_PLACES        10      /* places normales                          */
#define VIP_RESERVE       1       /* place supplementaire reservee aux VIP    */
#define QUEUE_SIZE        8       /* exp. 1 : essayer 3 puis 16               */
#define TIMEOUT_PUT       200     /* ms, timeout des producteurs              */
#define TIMEOUT_GET       2000    /* ms, exp. 2 : 200 / 2000 / 4000           */
#define TARIF_PAR_SEC     2       /* unites par seconde (simule)              */
#define STATS_PERIODE_MS  10000   /* periode du timer logiciel                */
#define STACK_WORDS       256     /* taille de pile (en mots de 32 bits)      */

/* Priorites (exp. 3 et 4 : on change ces valeurs) */
#define PRIO_ALARME       osPriorityRealtime
#define PRIO_GESTION      osPriorityAboveNormal
#define PRIO_BARRIERE     osPriorityNormal
#define PRIO_ENTREE       osPriorityNormal
#define PRIO_SORTIE       osPriorityNormal
#define PRIO_AFFICHAGE    osPriorityBelowNormal

/* ------------------------- FORMAT DU MESSAGE (32 bits) --------------------
 * bits 31-28 : type (1=ENTREE, 2=SORTIE)
 * bit  27    : vip
 * bits 26-16 : id voiture (0..2047)
 * bits 15-0  : timestamp en secondes
 * -------------------------------------------------------------------------*/
#define EVT_ENTREE  1U
#define EVT_SORTIE  2U

#define MSG_PACK(type, vip, id, ts) \
    ( ((uint32_t)(type) << 28) | ((uint32_t)(vip) << 27) | \
      (((uint32_t)(id) & 0x7FFU) << 16) | ((uint32_t)(ts) & 0xFFFFU) )
#define MSG_TYPE(m) ((uint8_t)(((m) >> 28) & 0xFU))
#define MSG_VIP(m)  ((uint8_t)(((m) >> 27) & 0x1U))
#define MSG_ID(m)   ((uint16_t)(((m) >> 16) & 0x7FFU))
#define MSG_TS(m)   ((uint16_t)((m) & 0xFFFFU))

/* ------------------------- OBJETS RTOS ----------------------------------- */
static osMessageQId  hQueue;
static osMutexId     hMutexPlaces;    /* protege places_libres + stats + table */
static osMutexId     hMutexAff;       /* protege printf                        */
static osSemaphoreId hSemBarriere;
static osSemaphoreId hSemAlarme;
static osSemaphoreId hSemStats;       /* donne par le timer, lu par Affichage  */
static osTimerId     hTimer;

/* ------------------------- DONNEES PARTAGEES ----------------------------- */
typedef struct {
    uint16_t id;
    uint16_t t_in;     /* seconde d'entree */
    uint8_t  vip;
    uint8_t  used;
    uint32_t seq;      /* ordre d'arrivee  */
} Place_t;

static Place_t  parking[MAX_PLACES + VIP_RESERVE];
static int32_t  places_libres = MAX_PLACES;   /* peut passer a -1 (VIP)       */
static uint32_t entrees = 0, sorties = 0, refusees = 0, perdus = 0;
/* refusees = parking plein ; perdus = queue pleine (timeout du Put)          */

/* ------------------------- OUTILS ---------------------------------------- */
/* printf redirige vers ITM (Keil fputc + CubeIDE __io_putchar) */
int fputc(int ch, FILE *f)
{
    (void)f;
    ITM_SendChar((uint32_t)ch);
    return ch;
}

int __io_putchar(int ch)
{
    ITM_SendChar((uint32_t)ch);
    return ch;
}

/* Affichage protege par mutex : evite le melange des lignes entre taches */
#define LOG(...) do { \
    osMutexWait(hMutexAff, osWaitForever); \
    printf("[%6lu ms] ", (unsigned long)osKernelSysTick()); \
    printf(__VA_ARGS__); \
    osMutexRelease(hMutexAff); \
} while (0)

static uint32_t Rnd(uint32_t min, uint32_t max)
{
    return min + ((uint32_t)rand() % (max - min + 1U));
}

static uint16_t Now_s(void)
{
    return (uint16_t)(osKernelSysTick() / osKernelSysTickFrequency);
}

/* ------------------------- TACHE : ENTREE (producteur 1) ------------------ */
static void StartEntree(void const *argument)
{
    uint32_t id = 0;
    uint8_t  vip;
    uint32_t msg;
    (void)argument;

    for (;;)
    {
        osDelay(Rnd(300, 1500));              /* une voiture arrive            */
        id++;
        vip = (Rnd(1, 10) == 1U) ? 1U : 0U;   /* 10 % de VIP                   */
        msg = MSG_PACK(EVT_ENTREE, vip, id, Now_s());

        if (osMessagePut(hQueue, msg, TIMEOUT_PUT) != osOK)
        {   /* queue pleine pendant plus de TIMEOUT_PUT : voiture perdue */
            osMutexWait(hMutexPlaces, osWaitForever);
            perdus++;
            osMutexRelease(hMutexPlaces);
            LOG("Entree  : voiture %lu PERDUE (queue pleine)\r\n", (unsigned long)id);
        }
    }
}

/* ------------------------- TACHE : SORTIE (producteur 2) ------------------ */
static void StartSortie(void const *argument)
{
    uint32_t id = 0;
    uint32_t msg;
    (void)argument;

    for (;;)
    {
        osDelay(Rnd(500, 2500));
        id++;
        msg = MSG_PACK(EVT_SORTIE, 0, id, Now_s());

        if (osMessagePut(hQueue, msg, TIMEOUT_PUT) != osOK)
        {
            osMutexWait(hMutexPlaces, osWaitForever);
            perdus++;
            osMutexRelease(hMutexPlaces);
            LOG("Sortie  : demande %lu PERDUE (queue pleine)\r\n", (unsigned long)id);
        }
    }
}

/* ------------------------- TACHE : GESTION (consommateur) ----------------- */
static void StartGestion(void const *argument)
{
    osEvent  evt;
    uint32_t m, seq = 0;
    uint8_t  type, vip;
    uint16_t id, ts, duree;
    int      i, idx, accepte, complet;
    int32_t  libres;
    uint32_t tarif;
    (void)argument;

    for (;;)
    {
        evt = osMessageGet(hQueue, TIMEOUT_GET);

        if (evt.status == osEventTimeout)
        {
            LOG("Gestion : parking inactif (aucun evenement)\r\n");
            continue;
        }
        if (evt.status != osEventMessage)
            continue;

        m    = evt.value.v;
        type = MSG_TYPE(m);
        vip  = MSG_VIP(m);
        id   = MSG_ID(m);
        ts   = MSG_TS(m);
        accepte = 0; complet = 0; duree = 0; tarif = 0;

        /* ---- section critique : on ne fait AUCUN printf dedans ---- */
        osMutexWait(hMutexPlaces, osWaitForever);

        if (type == EVT_ENTREE)
        {
            if (places_libres > 0 || (vip && places_libres > -VIP_RESERVE))
            {
                idx = -1;
                for (i = 0; i < MAX_PLACES + VIP_RESERVE; i++)
                    if (!parking[i].used) { idx = i; break; }

                if (idx >= 0)
                {
                    parking[idx].id   = id;
                    parking[idx].t_in = ts;
                    parking[idx].vip  = vip;
                    parking[idx].used = 1;
                    parking[idx].seq  = ++seq;
                    places_libres--;
                    entrees++;
                    accepte = 1;
                    if (places_libres <= 0) complet = 1;
                }
            }
            else
            {
                refusees++;
            }
        }
        else /* EVT_SORTIE : la voiture la plus ancienne repart */
        {
            idx = -1;
            for (i = 0; i < MAX_PLACES + VIP_RESERVE; i++)
                if (parking[i].used && (idx < 0 || parking[i].seq < parking[idx].seq))
                    idx = i;

            if (idx >= 0)
            {
                id    = parking[idx].id;
                vip   = parking[idx].vip;
                duree = (uint16_t)(ts - parking[idx].t_in);
                tarif = vip ? 0U : (uint32_t)duree * TARIF_PAR_SEC;
                parking[idx].used = 0;
                places_libres++;
                sorties++;
                accepte = 1;
            }
        }
        libres = places_libres;
        osMutexRelease(hMutexPlaces);
        /* ---- fin de section critique ---- */

        if (type == EVT_ENTREE)
        {
            if (accepte)
            {
                LOG("Gestion : ENTREE voiture %u%s -> places libres = %ld\r\n",
                    id, vip ? " (VIP)" : "", (long)(libres < 0 ? 0 : libres));
                osSemaphoreRelease(hSemBarriere);          /* ouvrir barriere */
                if (complet) osSemaphoreRelease(hSemAlarme);/* parking complet */
            }
            else
            {
                LOG("Gestion : voiture %u REFUSEE (parking plein)\r\n", id);
            }
        }
        else
        {
            if (accepte)
                LOG("Gestion : SORTIE voiture %u%s, duree %us, tarif %lu -> places libres = %ld\r\n",
                    id, vip ? " (VIP)" : "", duree, (unsigned long)tarif,
                    (long)(libres < 0 ? 0 : libres));
            else
                LOG("Gestion : sortie ignoree (parking vide)\r\n");
        }
    }
}

/* ------------------------- TACHE : BARRIERE ------------------------------- */
static void StartBarriere(void const *argument)
{
    (void)argument;
    for (;;)
    {
        osSemaphoreWait(hSemBarriere, osWaitForever);
        LOG("Barriere: OUVERTE\r\n");
        osDelay(500);
        LOG("Barriere: FERMEE\r\n");
    }
}

/* ------------------------- TACHE : ALARME --------------------------------- */
static void StartAlarme(void const *argument)
{
    (void)argument;
    for (;;)
    {
        osSemaphoreWait(hSemAlarme, osWaitForever);
        LOG("!!! ALARME : PARKING COMPLET !!!\r\n");
    }
}

/* ------------------------- TACHE : AFFICHAGE ------------------------------ */
static void StartAffichage(void const *argument)
{
    int32_t  libres;
    uint32_t e, s, r, p;
    (void)argument;

    for (;;)
    {
        osDelay(1000);

        osMutexWait(hMutexPlaces, osWaitForever);
        libres = places_libres; e = entrees; s = sorties; r = refusees; p = perdus;
        osMutexRelease(hMutexPlaces);

        if (libres < 0) libres = 0;
        LOG("Etat    : %ld/%d places libres\r\n", (long)libres, MAX_PLACES);

        /* Le timer a-t-il demande les statistiques ? (non bloquant) */
        if (osSemaphoreWait(hSemStats, 0) == osOK)
        {
            LOG("=== STATS : entrees=%lu sorties=%lu refusees=%lu perdues=%lu occupation=%lu%% ===\r\n",
                (unsigned long)e, (unsigned long)s, (unsigned long)r, (unsigned long)p,
                (unsigned long)(((MAX_PLACES - libres) * 100) / MAX_PLACES));
        }
    }
}

/* ------------------------- CALLBACK TIMER --------------------------------- */
/* Doit rester COURT et ne jamais bloquer : on ne fait que signaler. */
static void CallbackStats(void const *argument)
{
    (void)argument;
    osSemaphoreRelease(hSemStats);
}

/* ------------------------- INITIALISATION --------------------------------- */
static void Erreur(const char *msg)
{
    printf("ERREUR creation : %s (heap/stack ?)\r\n", msg);
    for (;;) { }
}

void Parking_Init(void)
{
    osThreadId t;

    /* Active ITM pour le printf du simulateur */
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    ITM->TCR |= ITM_TCR_ITMENA_Msk;
    ITM->TER |= 1UL;

    srand(12345U);

    /* ---- Queue ---- */
    osMessageQDef(QueueEvents, QUEUE_SIZE, uint32_t);
    hQueue = osMessageCreate(osMessageQ(QueueEvents), NULL);
    if (hQueue == NULL) Erreur("queue");

    /* ---- Mutex ---- */
    osMutexDef(MutexPlaces);
    hMutexPlaces = osMutexCreate(osMutex(MutexPlaces));
    osMutexDef(MutexAff);
    hMutexAff = osMutexCreate(osMutex(MutexAff));
    if (hMutexPlaces == NULL || hMutexAff == NULL) Erreur("mutex");

    /* ---- Semaphores binaires (on les vide au depart) ---- */
    osSemaphoreDef(SemBarriere);
    hSemBarriere = osSemaphoreCreate(osSemaphore(SemBarriere), 1);
    osSemaphoreDef(SemAlarme);
    hSemAlarme = osSemaphoreCreate(osSemaphore(SemAlarme), 1);
    osSemaphoreDef(SemStats);
    hSemStats = osSemaphoreCreate(osSemaphore(SemStats), 1);
    if (!hSemBarriere || !hSemAlarme || !hSemStats) Erreur("semaphore");
    osSemaphoreWait(hSemBarriere, 0);
    osSemaphoreWait(hSemAlarme, 0);
    osSemaphoreWait(hSemStats, 0);

    /* ---- Taches ---- */
    osThreadDef(Alarme,    StartAlarme,    PRIO_ALARME,    0, STACK_WORDS);
    t = osThreadCreate(osThread(Alarme), NULL);    if (!t) Erreur("Alarme");
    osThreadDef(Gestion,   StartGestion,   PRIO_GESTION,   0, STACK_WORDS);
    t = osThreadCreate(osThread(Gestion), NULL);   if (!t) Erreur("Gestion");
    osThreadDef(Barriere,  StartBarriere,  PRIO_BARRIERE,  0, STACK_WORDS);
    t = osThreadCreate(osThread(Barriere), NULL);  if (!t) Erreur("Barriere");
    osThreadDef(Entree,    StartEntree,    PRIO_ENTREE,    0, STACK_WORDS);
    t = osThreadCreate(osThread(Entree), NULL);    if (!t) Erreur("Entree");
    osThreadDef(Sortie,    StartSortie,    PRIO_SORTIE,    0, STACK_WORDS);
    t = osThreadCreate(osThread(Sortie), NULL);    if (!t) Erreur("Sortie");
    osThreadDef(Affichage, StartAffichage, PRIO_AFFICHAGE, 0, STACK_WORDS);
    t = osThreadCreate(osThread(Affichage), NULL); if (!t) Erreur("Affichage");

    /* ---- Timer logiciel periodique ---- */
    osTimerDef(TimerStats, CallbackStats);
    hTimer = osTimerCreate(osTimer(TimerStats), osTimerPeriodic, NULL);
    if (hTimer == NULL) Erreur("timer");
    osTimerStart(hTimer, STATS_PERIODE_MS);
}
