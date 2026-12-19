# -*- coding: utf-8 -*-
"""
simulation.py - "Jumeau" Python du programme parking.c.

Meme architecture que le code FreeRTOS, avec les objets equivalents
de Python :

    FreeRTOS / CMSIS-RTOS v1          Python (module threading / queue)
    ------------------------          ---------------------------------
    osThreadCreate (6 taches)    ->   threading.Thread (6 threads)
    osMessageQ  (hQueue, 8)      ->   queue.Queue(maxsize=8)
    osMessagePut(.., 200 ms)     ->   Queue.put(timeout=0.2)
    osMessageGet(.., 2000 ms)    ->   Queue.get(timeout=2.0)
    osMutex (hMutexPlaces)       ->   threading.Lock
    osSemaphore (binaire)        ->   threading.Semaphore(0)
    osTimer periodique (10 s)    ->   thread "timer" qui libere hSemStats

Attention : Python n'a pas de priorites de threads ni de preemption temps reel.
Les priorites restent celles du code C ; ici on montre le FONCTIONNEMENT
(qui envoie quoi a qui), pas l'ordonnancement exact.

Chaque action est envoyee a l'interface par la fonction `publier(evt)`
(un signal Qt, donc sans risque entre threads).
"""
import queue
import random
import threading
import time

from protocole import (EVT_ENTREE, EVT_SORTIE, MAX_PLACES, VIP_RESERVE, TARIF_PAR_SEC,
                       TIMEOUT_PUT_MS, msg_pack, msg_type, msg_vip, msg_id, msg_ts, msg_str)


class SimulationParking:
    def __init__(self, publier, queue_size=8, timeout_get_ms=2000,
                 stats_ms=10000, vitesse=1.0, graine=12345):
        self.publier = publier
        self.queue_size = queue_size
        self.timeout_get_ms = timeout_get_ms
        self.stats_ms = stats_ms
        self.vitesse = vitesse                 # 2.0 = deux fois plus vite
        random.seed(graine)

        # ---- objets "RTOS" ----
        self.hQueue = queue.Queue(maxsize=queue_size)
        self.hMutexPlaces = threading.Lock()
        self.hSemBarriere = threading.Semaphore(0)
        self.hSemAlarme = threading.Semaphore(0)
        self.hSemStats = threading.Semaphore(0)

        # ---- donnees partagees (protegees par hMutexPlaces) ----
        self.parking = [None] * (MAX_PLACES + VIP_RESERVE)   # dict ou None
        self.places_libres = MAX_PLACES
        self.entrees = self.sorties = self.refusees = self.perdus = 0
        self.recette = 0
        self.seq = 0

        # ---- controle ----
        self.actif = threading.Event()        # pause / reprise
        self.stop = threading.Event()
        self.t0 = time.monotonic()
        self.temps_pause = 0.0
        self.debut_pause = None
        self.threads = []
        self.rafale = 0                       # voitures a envoyer d'un coup
        self.vip_force = False

    # ------------------------------------------------------------------ outils
    def now_ms(self):
        t = time.monotonic()
        pause = self.temps_pause + ((t - self.debut_pause) if self.debut_pause else 0)
        return int((t - self.t0 - pause) * 1000 * self.vitesse)

    def attendre(self, ms, interrompre=None):
        """osDelay : dort `ms` millisecondes simulees (respecte pause et arret)."""
        fin = time.monotonic() + ms / 1000.0 / self.vitesse
        while not self.stop.is_set():
            if interrompre and interrompre():
                return
            if not self.actif.is_set():
                self.actif.wait(0.1)
                fin += 0.1
                continue
            reste = fin - time.monotonic()
            if reste <= 0:
                return
            time.sleep(min(reste, 0.05))

    def contenu_file(self):
        """Copie du contenu de la file (pour l'affichage seulement)."""
        with self.hQueue.mutex:
            return list(self.hQueue.queue)

    def log(self, tache, typ, texte, **info):
        if self.stop.is_set():
            return
        t = self.now_ms()
        if "file" in info:
            info["contenu"] = self.contenu_file()
        evt = {"t_ms": t, "type": typ, "tache": tache,
               "ligne": "[%6d ms] %s" % (t, texte)}
        evt.update(info)
        self.publier(evt)

    # ------------------------------------------------------------------ taches
    def tache_entree(self):
        ident = 0
        while not self.stop.is_set():
            if self.rafale > 0:
                self.rafale -= 1
                self.attendre(30)
            else:
                self.attendre(random.randint(300, 1500), lambda: self.rafale > 0)
            if self.stop.is_set():
                break
            ident += 1
            vip = 1 if (self.vip_force or random.randint(1, 10) == 1) else 0
            self.vip_force = False
            m = msg_pack(EVT_ENTREE, vip, ident, self.now_ms() // 1000)
            try:
                self.hQueue.put(m, timeout=TIMEOUT_PUT_MS / 1000.0 / self.vitesse)
                self.log("Entree", "put", "Entree  : osMessagePut %s" % msg_str(m),
                         file=self.hQueue.qsize(), silencieux=True)
            except queue.Full:
                with self.hMutexPlaces:
                    self.perdus += 1
                self.log("Entree", "perdu", "Entree  : voiture %d PERDUE (queue pleine)" % ident,
                         id=ident, file=self.hQueue.qsize())

    def tache_sortie(self):
        ident = 0
        while not self.stop.is_set():
            self.attendre(random.randint(500, 2500))
            if self.stop.is_set():
                break
            ident += 1
            m = msg_pack(EVT_SORTIE, 0, ident, self.now_ms() // 1000)
            try:
                self.hQueue.put(m, timeout=TIMEOUT_PUT_MS / 1000.0 / self.vitesse)
                self.log("Sortie", "put", "Sortie  : osMessagePut %s" % msg_str(m),
                         file=self.hQueue.qsize(), silencieux=True)
            except queue.Full:
                with self.hMutexPlaces:
                    self.perdus += 1
                self.log("Sortie", "perdu", "Sortie  : demande %d PERDUE (queue pleine)" % ident,
                         id=ident, file=self.hQueue.qsize())

    def tache_gestion(self):
        while not self.stop.is_set():
            if not self.actif.is_set():
                self.actif.wait(0.1)
                continue
            # Petite duree de traitement : rend visible le remplissage de la file
            self.attendre(150)
            try:
                m = self.hQueue.get(timeout=self.timeout_get_ms / 1000.0 / self.vitesse)
            except queue.Empty:
                if self.actif.is_set() and not self.stop.is_set():
                    self.log("Gestion", "inactif", "Gestion : parking inactif (aucun evenement)")
                continue

            typ, vip, ident, ts = msg_type(m), msg_vip(m), msg_id(m), msg_ts(m)
            accepte = complet = False
            duree = tarif = 0
            place = -1
            # ---- section critique (aucun affichage dedans) ----
            with self.hMutexPlaces:
                if typ == EVT_ENTREE:
                    if self.places_libres > 0 or (vip and self.places_libres > -VIP_RESERVE):
                        for i, p in enumerate(self.parking):
                            if p is None:
                                place = i
                                break
                        if place >= 0:
                            self.seq += 1
                            self.parking[place] = {"id": ident, "t_in": ts, "vip": vip, "seq": self.seq}
                            self.places_libres -= 1
                            self.entrees += 1
                            accepte = True
                            complet = self.places_libres <= 0
                    else:
                        self.refusees += 1
                else:
                    occ = [(p["seq"], i) for i, p in enumerate(self.parking) if p]
                    if occ:
                        place = min(occ)[1]
                        p = self.parking[place]
                        ident, vip = p["id"], p["vip"]
                        duree = (ts - p["t_in"]) & 0xFFFF
                        tarif = 0 if vip else duree * TARIF_PAR_SEC
                        self.parking[place] = None
                        self.places_libres += 1
                        self.sorties += 1
                        self.recette += tarif
                        accepte = True
                libres = self.places_libres
            # ---- fin section critique ----
            aff = max(libres, 0)
            q = self.hQueue.qsize()
            if typ == EVT_ENTREE:
                if accepte:
                    self.log("Gestion", "entree", "Gestion : ENTREE voiture %d%s -> places libres = %d"
                             % (ident, " (VIP)" if vip else "", aff),
                             id=ident, vip=bool(vip), libres=libres, place=place, file=q)
                    self.hSemBarriere.release()
                    if complet:
                        self.hSemAlarme.release()
                else:
                    self.log("Gestion", "refus", "Gestion : voiture %d REFUSEE (parking plein)" % ident,
                             id=ident, file=q)
            else:
                if accepte:
                    self.log("Gestion", "sortie", "Gestion : SORTIE voiture %d%s, duree %ds, tarif %d -> places libres = %d"
                             % (ident, " (VIP)" if vip else "", duree, tarif, aff),
                             id=ident, vip=bool(vip), duree=duree, tarif=tarif, libres=libres, place=place, file=q)
                else:
                    self.log("Gestion", "sortie_vide", "Gestion : sortie ignoree (parking vide)", file=q)

    def tache_barriere(self):
        while not self.stop.is_set():
            if not self.hSemBarriere.acquire(timeout=0.2):
                continue
            self.log("Barriere", "barriere", "Barriere: OUVERTE", ouverte=True)
            self.attendre(500)
            self.log("Barriere", "barriere", "Barriere: FERMEE", ouverte=False)

    def tache_alarme(self):
        while not self.stop.is_set():
            if self.hSemAlarme.acquire(timeout=0.2):
                self.log("Alarme", "alarme", "!!! ALARME : PARKING COMPLET !!!")

    def tache_affichage(self):
        while not self.stop.is_set():
            self.attendre(1000)
            if self.stop.is_set():
                break
            with self.hMutexPlaces:
                libres, e, s, r, p = (self.places_libres, self.entrees, self.sorties,
                                      self.refusees, self.perdus)
            libres = max(libres, 0)
            self.log("Affichage", "etat", "Etat    : %d/%d places libres" % (libres, MAX_PLACES), libres=libres)
            if self.hSemStats.acquire(blocking=False):      # osSemaphoreWait(hSemStats, 0)
                occ = (MAX_PLACES - libres) * 100 // MAX_PLACES
                self.log("Affichage", "stats",
                         "=== STATS : entrees=%d sorties=%d refusees=%d perdues=%d occupation=%d%% ===" % (e, s, r, p, occ),
                         entrees=e, sorties=s, refusees=r, perdues=p, occupation=occ)

    def timer_stats(self):
        """osTimer periodique : le callback ne fait QUE liberer hSemStats."""
        while not self.stop.is_set():
            self.attendre(self.stats_ms)
            if not self.stop.is_set():
                self.hSemStats.release()
                self.log("Timer", "timer", "Timer   : CallbackStats -> hSemStats", silencieux=True)

    # ------------------------------------------------------------------ controle
    def demarrer(self):
        self.actif.set()
        for nom, f in [("Alarme", self.tache_alarme), ("Gestion", self.tache_gestion),
                       ("Barriere", self.tache_barriere), ("Entree", self.tache_entree),
                       ("Sortie", self.tache_sortie), ("Affichage", self.tache_affichage),
                       ("Timer", self.timer_stats)]:
            t = threading.Thread(target=f, name=nom, daemon=True)
            t.start()
            self.threads.append(t)
        self.log("Init", "init", "Init    : 6 taches + 1 timer crees, file de %d messages" % self.queue_size)

    def pause(self, en_pause):
        if en_pause and self.actif.is_set():
            self.actif.clear()
            self.debut_pause = time.monotonic()
        elif not en_pause and not self.actif.is_set():
            self.temps_pause += time.monotonic() - self.debut_pause
            self.debut_pause = None
            self.actif.set()

    def arreter(self):
        self.stop.set()
        self.actif.set()
        fin = time.monotonic() + 1.0
        for t in self.threads:
            t.join(max(0.0, fin - time.monotonic()))
