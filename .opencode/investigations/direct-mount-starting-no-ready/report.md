# Rapport d'investigation — `safecor_direct_mount` bloqué en STARTING, aucun READY sur MQTT

- **ID d'investigation :** `direct-mount-starting-no-ready`
- **Espace de travail :** `.opencode/investigations/direct-mount-starting-no-ready/`
- **Statut final :** `COMPLETED` (au niveau de preuve atteignable en lecture seule)
- **Date du relevé live :** 2026-12-16 22:02:57 (heure réelle Dom0), boot ~17:41:57, soit ~4h20 après.
- **Cause racine :** **CONFIRMÉE** jusqu'aux limites des données live — le contrôleur `sys-usb`
  `direct_mount` a cessé de publier/journaliser après **17:42:01.763** ; les deux chemins vers READY
  (thread de boot + supervisor 5 s) sont morts avec lui ; le `"starting"` rétentionné est un message
  périmé d'un publisher mort. **Cause exacte de l'inaction du contrôleur : NON IDENTIFIÉE** (lacunes
  forensiques — voir §7).

---

## 1. Énoncé du problème

Le composant `safecor_direct_mount` (domaine `sys-usb`, « Direct USB mount ») reste en état
`"starting"` sur le bus MQTT. Il ne publie jamais `"ready"` et aucun disque USB n'est jamais monté en
lecture seule dans les DomU antivirus (`saphir-av-clamav`, `saphir-av-eset`). Objectif : déterminer en
lecture seule pourquoi aucun READY n'est publié.

## 2. Environnement et versions

- Appliance Saphir/Safecor multi-VM (Xen), Alpine Linux, Python 3.9+, bus MQTT.
- Domaines : Dom0 + `sys-usb` (id 1), `saphir-gui` (id 2), `saphir-av-clamav` (id 3),
  `saphir-av-eset` (id 4) — tous **running** (`xl list`, EXP-002), domids xenstore corrects.
- Log de bus autoritaire : Dom0 `/var/log/safecor/messages.log` (svc-mqtt-logger `mosquitto_sub -t # -v`) ;
  **timestamps externes = heure réelle Dom0** (vérifié par calcul d'uptime, EXP-003).
- Décalage d'horloge : les champs `datetime` embarqués des DomU et syslog-ng Dom0 sont en retard
  d'environ 1 h sur l'heure réelle Dom0. Toute chronologie doit utiliser les timestamps externes de
  `messages.log`.
- Accès : Dom0 en SSH `admin` (lecture seule) ; console DomU **root sans mot de passe** via
  `console_probe2.py` (sonde pty ; la conclusion initiale « bloquée au login » était une erreur de
  méthode — cf. EXP-005).

## 3. Faits confirmés

1. **État rétentionné MQTT** `system/components/safecor_direct_mount/state` = `"starting"` 4h20 après
   le boot (EXP-003). Le bus MQTT est **vivant et sain** (messages `energy/state` circulant au moment du
   relevé, batterie 99 %).
2. **Timeline de boot** (EXP-001, heures réelles Dom0) :
   - `17:41:56` — `safecor_direct_mount` enregistré `"starting"` (L8), re-publié `"starting"` (L21).
   - `17:41:57.056` — démarrage du canal SFTP `saphir-av-clamav` (domid 3, mode ro) (L12).
   - `17:41:57.099` — « Channel for saphir-av-clamav is dead (domid 3), restarting » (L15) — **course de
     boot**, 43 ms après le démarrage.
   - `17:42:01.732` — démarrage du canal SFTP `saphir-av-eset` (domid 4, mode ro) (L29).
   - `17:42:01.763` — « Channel for saphir-av-clamav restarted successfully » (L30) = **DERNIÈRE ligne
     du contrôleur sys-usb**.
   - `17:42:03.420` — DMM clamav « direct_mount enabled (mode=ro) » (L39).
   - `17:42:13.715` — DMM eset « direct_mount enabled (mode=ro) » (L52).
   - `17:42:30` — gui « direct_mount is not enabled for this domain, exiting » (L65).
3. **Aucun READY, aucun résultat de liveness** : `safecor_direct_mount/state` n'a été publié que
   **2 fois**, les deux `"starting"` (EXP-004) ; les lignes « All SFTP channels are alive » /
   « component READY » du supervisor apparaissent **0 fois** (EXP-004).
4. **Aucun trafic DMM** : zéro message sur tout topic `system/direct-mount/*`, aucun état rétentionné,
   aucun événement de montage (les 3 occurrences « mount » sont du bruit de boot) (EXP-004).
5. **Modèle de supervision du contrôleur** : lancé **une seule fois** via openrc (`rc-update add` +
   `rc-service start` dans `safecor-sys-usb.post-install`), **sans respawn** ; l'initd utilise
   `start-stop-daemon --background --make-pidfile --user svc-sys-usb-controller` et **jette stderr** ;
   `_restart_monitor.py` ne gère que les requêtes `restart_domain` et ne relance **jamais** le
   contrôleur.

**Faits LIVE ajoutés (console DomU, EXP-005..010) :**

6. **Accès console DomU validé** : root **sans mot de passe** sur sys-usb (1), clamav (3), eset (4)
   (pas d'invite de mot de passe — shell direct). La conclusion précédente « login bloqué » était une
   **erreur de méthode** (sonde sans flux de login, timers fixes) — confirmée a posteriori par les logs
   d'eset (« root login on 'hvc0' » de nos tentatives).
7. **Contrôleur sys-usb MORT (pas hung)** : pidfile 2631 vs `/proc/2631` absent ;
   `rc-service safecor-sys-usb-controller status` = **`crashed`** ; pas de trace dans `ps` ; déconnexion
   MQTT `sys-usb` à 16:42:03 DomU ; pas de SIGTERM externe, pas d'OOM/segfault, pas de core dump
   (EXP-006/007/008).
8. **Log de cycle de vie des canaux complet** (`/var/log/safecor/direct-mount.log`, 423 o) : s'arrête à
   « Channel for saphir-av-clamav restarted successfully » (16:42:01 DomU) — **la ligne de succès eset
   n'a jamais été écrite** ⇒ mort pendant le démarrage du canal eset (EXP-007).
9. **Canaux SFTP vivants mais orphelins** : 4 processus (clamav 3614 socat + 3620 vchan ; eset 3828
   socat + 3830 vchan) ALIVE via `/proc`, pidfiles correspondants, sockets présentes, nœuds xenstore
   établis ⇒ `sftp_channel_alive()` = True pour les deux canaux (EXP-008).
10. **DMM clamav et eset VIVANTS** : pidfiles 2696/2725 = processus réels, `status: started`, connectés
    au bus aux heures exactes du boot, `/media/usb` vide (= normal sans disque inséré), aucun
    OOM/segfault (EXP-009/010).
11. **DMM de sys-usb (3081) mort normalement** : connecté puis déconnecté à +1 s (16:41:59) — chemin
    « direct_mount is not enabled for this domain, exiting » (sys-usb ne monte pas d'USB).

## 4. Réponses aux 6 questions

### Q1 — État courant de `safecor_direct_mount`
Les 4 DomU tournent, domids corrects. L'état MQTT rétentionné reste `"starting"` 4h20 après le boot.
Le bus est sain. Le temps CPU de `sys-usb` n'est que de 187 s sur 4h21 — cohérent avec un DomU dont le
contrôleur principal s'est arrêté tôt. **Le composant est le seul publisher silencieux ; le domaine est
vivant mais son contrôleur ne fait plus rien.**

### Q2 — Résultat de liveness du chemin de boot — **clos au niveau LIVE**
Le chemin `__start_direct_mount_channels` a démarré les canaux clamav (17:41:57) et eset (17:42:01),
clamav a été déclaré « dead, restarting » puis « restarted successfully » (17:42:01.763). **La dernière
ligne du contrôleur est exactement là.** Le log de cycle de vie des canaux
(`/var/log/safecor/direct-mount.log`, 423 o, complet) s'arrête là aussi : **la ligne de succès pour le
canal eset n'a jamais été écrite** — le contrôleur est mort **pendant le démarrage du canal eset**, entre
17:42:01.763 et 17:42:03 (déconnexion MQTT `sys-usb` vue dans le syslog DomU, EXP-007).

**Verdict LIVE (console, EXP-006/008) : le contrôleur est MORT, pas suspendu.**
- pidfile `/var/run/safecor-sys-usb-controller.pid` = 2631 mais `/proc/2631` **absent** ;
- `rc-service safecor-sys-usb-controller status` → **`crashed`** (openrc lui-même le confirme) ;
- aucune trace dans `ps`, aucun SIGTERM externe sur 2631 dans syslog, pas d'OOM ni de segfault dans
  `dmesg`, pas de core dump ;
- l'Input Daemon est un **thread** du contrôleur (même PID 2631) — mort avec lui.

La cause exacte reste NON IDENTIFIÉE (stderr jeté par l'initd ⇒ traceback perdu vers /dev/null). Le
scénario le plus probable est une **exception non catchée dans le flux de démarrage du canal eset**
(PROBABLE, non confirmé — cf. §6). Le chemin de boot n'a jamais atteint son verdict.

### Q3 — État réel des canaux vs `sftp_channel_alive()` — **clos au niveau LIVE**
Évaluation manuelle de `sftp_channel_alive()` sur l'état live (EXP-008) :
- pidfiles canaux : socat clamav **3614 ALIVE**, vchan clamav **3620 ALIVE**, socat eset **3828 ALIVE**,
  vchan eset **3830 ALIVE** (tous vérifiés via `/proc/<pid>`) ;
- sockets `vchan-saphir-av-{clamav,eset}.sock` présents ; nœuds xenstore vchan établis (ring-ref +
  event-channel) ;
⇒ **`sftp_channel_alive()` = True pour les DEUX canaux.** L'infrastructure de canaux est **vivante mais
orpheline** : le seul supervisor qui l'aurait utilisée est mort avec le contrôleur. Le blocage permanent
ne s'explique donc **pas** par des canaux morts. *(Hypothèse (b) rejetée — maintenant avec preuve live.)*

### Q4 — Statut des DMM clamav/eset : mort réelle ou artefact pidfile ? — **clos au niveau LIVE**
Sondage console des deux DomU (EXP-009/010) :
- **clamav (domid 3)** : `/etc/init.d/direct-mount status` = `started` ; pidfile 2696 = processus réel
  (`start-direct-mount.py`) présent dans `/proc` ⇒ **DMM VIVANT, statut honnête** ; connecté au bus à
  16:42:03 DomU (= 17:42:03.420 Dom0, exactement le « direct_mount enabled » du boot) ; aucun OOM/segfault.
- **eset (domid 4)** : idem, pidfile 2725 = processus réel, `started`, connecté à 16:42:13 DomU
  (= 17:42:13.715 Dom0) ; aucun OOM/segfault.
- `/media/usb` **vide sur les deux** = **normal** : aucun disque USB inséré, le montage n'a lieu que sur
  événement de disque.
- Les DMM n'ont **jamais** publié sur `system/direct-mount/state` ni déclenché de montage (EXP-004) :
  le DMM ne monte que **déclenché** par le READY du contrôleur ; le contrôleur étant mort d'abord, il n'y
  a eu **aucun déclenchement** ⇒ DMM **idle, jamais monté** — victime en aval, pas la cause.
- Le statut openrc « crashed » vu précédemment pour les DMM est un **artefact pidfile** (processus
  `run()` bloquant), pas une mort réelle — confirmé ici par `status: started` + processus vivant.

### Q5 — Vivacité du supervisor / `__channels_domids` — **clos au niveau LIVE**
Les lignes READY/liveness du supervisor apparaissent **0 fois** ; aucune activité du supervisor après
17:42:01. Le supervisor `__channel_supervisor` (tick 5 s, try/except par tick) et `__reconcile_channels`
(suivi de `__channels_domids`) **tournent dans le processus du contrôleur** — confirmés morts avec lui
(processus 2631 absent de `/proc`, EXP-006/008). Comme il n'existe **aucun mécanisme de respawn**
(contrôleur lancé une fois via openrc ; restart-monitor ne le relance pas), l'état `__channels_domids`
est **figé** et aucune réconciliation n'est rejouée. **C'est pourquoi le blocage est permanent** — le
supervisor n'est pas « vivant mais inactif », il a disparu avec le processus (verdict MORT, pas hung).

### Q6 — Verdict sur les hypothèses (a)–(f)
- **(a) Course de boot** : **PARTIELLEMENT CONFIRMÉE** (redémarrage réel du canal clamav au boot,
  documenté) mais **lien causal avec la panne NON Prouvé** — le redémarrage a réussi, puis le
  contrôleur est mort pendant le démarrage du canal eset (EXP-007).
- **(b) Canaux morts ⇒ READY retenu** : **REJETÉE — avec preuve LIVE** : `sftp_channel_alive()` évalué
  à la main sur l'état courant = **True pour les deux canaux** (pidfiles 3614/3620/3828/3830 ALIVE,
  sockets, xenstore établis — EXP-008). Canaux vivants mais **orphelins** (supervisor mort).
- **(c) READY publié mais perdu** : **REJETÉE** (aucun READY jamais publié ; état publié 2 fois, les
  deux « starting »).
- **(d) Supervisor a détecté READY mais échec de publication** : **REJETÉE** (le supervisor n'a jamais
  journalisé READY — il est mort avec le contrôleur, processus confirmé DEAD en LIVE).
- **(e) DMM DomU en crash** : **REJETÉE — avec preuve LIVE** : DMM clamav (pid 2696) et eset (pid 2725)
  **VIVANTS**, `status: started`, connectés aux heures exactes du boot, `/media/usb` vide = normal
  (EXP-009/010). DMM idle, jamais déclenchés ; victime en aval.
- **(f) Panne bridge/bus MQTT** : **REJETÉE** (bridges connectés au boot, bus sain, my_config répondu).

## 5. Expériences significatives et résultats
- **EXP-001** (fenêtre de boot `messages.log`) : timeline ci-dessus ; dernière ligne contrôleur
  17:42:01.763 ; aucun READY.
- **EXP-002** (`xl list` + domids) : 4 DomU running, sys-usb CPU 187 s.
- **EXP-003** (état live + horloge) : état rétentionné « starting » 4h20 après boot ; bus vivant ;
  calcul d'uptime confirme que les timestamps `messages.log` = heure réelle Dom0.
- **EXP-004** (état DMM depuis le bus) : zéro trafic DMM, 0 ligne READY supervisor, état
  `direct_mount` publié exactement 2 fois (« starting »).
- **EXP-005** (console, domid 1) : accès root sans mot de passe validé ; `uptime` = 4:30, charge 0.01.
- **EXP-006** (console, domid 1) : contrôleur 2631 **DEAD** (pidfile vs `/proc`, `rc-service`
  `crashed`) ; 4 processus de canaux ALIVE ; DMM sys-usb 3081 mort normalement (+1 s).
- **EXP-007** (console, domid 1) : fenêtre de mort 16:42:00–03 ; log de cycle de vie des canaux
  complet (423 o) sans ligne eset ; PID 3343/3347 = 1ʳᵉ tentative clamav (SIGTERM 16:42:00, logique
  de restart du contrôleur) ; pas de SIGTERM sur 2631 ; pas d'OOM/segfault.
- **EXP-008** (console, domid 1) : évaluation manuelle de `sftp_channel_alive()` = **True** pour les
  deux canaux (pidfiles 3614/3620/3828/3830 ALIVE, sockets, xenstore) ; preuve finale contrôleur mort.
- **EXP-009** (console, domid 3) : DMM clamav **VIVANT** (pidfile 2696 réel, `started`), connecté à
  l'heure exacte du boot, `/media/usb` vide = normal, aucun OOM/segfault.
- **EXP-010** (console, domid 4) : DMM eset **VIVANT** (pidfile 2725 réel, `started`), idem clamav ;
  les logs d'eset confirment que les anciennes sondes atteignaient le prompt de login (erreur de
  méthode, pas de blocage).
- **Lectures de code** : chemins READY/supervisor/liveness, modèle de lancement openrc sans respawn,
  artefact pidfile DMM, topologie MQTT par-DomU. *(Détails dans `commands.md`.)*

## 6. Cause racine (et statut)

**Cause racine — CONFIRMÉE (dans la limite des données live, maintenant au niveau processus) :** le
processus contrôleur `direct_mount` de `sys-usb` (PID 2631) est **MORT** — preuve live : pidfile vs
`/proc/2631` absent, `rc-service` = `crashed`, déconnexion MQTT à 17:42:03. Il est mort **pendant le
démarrage du canal eset**, entre 17:42:01.763 (dernière ligne de son log de cycle de vie) et 17:42:03
(déconnexion MQTT), **sans jamais écrire la ligne de succès du canal eset**. Les deux chemins vers
READY — la vérification de liveness finale du thread de boot **et** le supervisor à 5 s — s'exécutent
**dans ce processus** et sont morts avec lui. Le `"starting"` rétentionné est un message périmé d'un
publisher mort. Comme il n'existe **aucun mécanisme de respawn** (contrôleur lancé une fois via openrc ;
restart-monitor ne gère que `restart_domain`), le composant reste `"starting"` indéfiniment, les canaux
SFTP survivent **orphelins** (`sftp_channel_alive()` = True mais plus personne pour les superviser) et
les DMM ne sont jamais déclenchés.

**Preuves :** dernière ligne contrôleur 17:42:01.763 + log de cycle de vie complet sans ligne eset
(EXP-001/007) ; pidfile 2631 vs `/proc` absent + `rc-service crashed` + déconnexion MQTT (EXP-006/008) ;
0 ligne READY/liveness, état publié 2 fois « starting » (EXP-004) ; bus sain et état figé 4h20
(EXP-003) ; DMM clamav/eset vivants et jamais déclenchés (EXP-009/010) ; absence de respawn dans le code
de packaging/supervision.

**Cause exacte de la mort du contrôleur — NON IDENTIFIÉE (scénario le plus probable : exception non
catchée — PROBABLE, non confirmé).** La mort est **silencieuse** : pas de SIGTERM externe sur 2631
(syslog), pas d'OOM ni de segfault (`dmesg`), pas de core dump (`ulimit -c 0`, `/var/crash` vide), et
surtout **stderr/stdout du contrôleur sont jetés par l'initd** (`start-stop-daemon --background` sans
`--errfile`) ⇒ tout traceback aurait été perdu vers `/dev/null`. Le timing (mort dans l'intervalle
spawn-canal-eset → log de succès) pointe vers le flux `start_sftp_channel("saphir-av-eset", …)`.
Lacunes forensiques restantes : pas de capture console à l'époque des faits, tampon noyau pivoté, syslog
DomU non transféré vers Dom0.

## 7. Incertitudes et limites
- **Tranché (live)** : la distinction **mort vs processus suspendu (hung)** du contrôleur est résolue —
  le contrôleur est **MORT** (pidfile vs `/proc`, `rc-service crashed`, déconnexion MQTT).
- La **raison exacte** de la mort (exception non catchée, signal, OOM, bug) n'est pas identifiable —
  stderr jeté par l'initd, pas de core dump, syslog DomU non centralisé. Le scénario le plus probable
  (exception non catchée pendant le démarrage du canal eset) reste **probable, non confirmé** : la
  fenêtre de mort est documentée mais le traceback est perdu. La course de boot (a) est une anomalie
  réelle mais son lien causal n'est pas établi.
- ~~Console DomU bloquée au login~~ — **lever de l'incertitude** : l'accès console fonctionne (root,
  sans mot de passe) ; Q2/Q3/Q4/Q5 sont clos au niveau **preuve live** (EXP-005..010). L'ancienne
  conclusion « login bloqué » était une erreur de méthode de sonde (pas de flux de login).
- Observations sys-usb de la session précédente (déconnexion mosquitto « sys-usb », `rc-service`
  « crashed », pidfile 2631, PIDs des canaux) : **désormais re-vérifiées et confirmées** par la sonde
  console (EXP-006/008).

## 8. Actions de correction recommandées (NON appliquées)
1. **Respawn/supervision du contrôleur** : ajouter un mécanisme de redémarrage (supervision openrc /
   watchdog / respawn) pour `safecor-sys-usb-controller`, afin qu'une mort du processus ne fige plus
   définitivement le composant en « starting ».
2. **Capture de stderr/stdout** du contrôleur dans l'initd (aujourd'hui jeté) + conservation des core
   dumps, pour pouvoir identifier la cause d'un arrêt à l'avenir.
3. **Transférer les logs syslog des DomU vers Dom0** (ou les centraliser) pour supprimer la lacune
   forensique principale.
4. **Corriger la course de boot** du canal clamav (redémarrage 43 ms après démarrage) pour éviter un
   restart inutile pendant la fenêtre de settle du thread de boot.
5. **Assainir l'artefact pidfile** qui produit le statut openrc « crashed » trompeur pour les DMM
   (processus bloquants `run()`).
6. **Rapprocher les horloges** (DomU/syslog-ng en retard d'environ 1 h) pour fiabiliser les chronologies.
7. **(Ortogonal, hors sujet direct_mount)** : enquêter séparément sur l'erreur ESET 17:43:14
   « engine not ready: container STOPPED after 121 checks; giving up ».

## 9. Artefacts et références
- `objective.md`, `plan.md`, `hypotheses.md`, `findings.md`, `commands.md`, `report.md` (cet espace).
- Preuves boot : `logs/EXP-001-messages-log-boot-window.log`, `logs/EXP-002-domains-domids.log`,
  `logs/EXP-003-live-final-state.log`, `logs/EXP-004-dmm-state-check.log`.
- Preuves LIVE (console DomU) : `logs/EXP-005-console-access-validation.log`,
  `logs/EXP-006-sysusb-controller-process-state.log`, `logs/EXP-007-sysusb-death-window.log`,
  `logs/EXP-008-sysusb-channel-alive-eval.log`, `logs/EXP-009-clamav-dmm-live.log`,
  `logs/EXP-010-eset-dmm-live.log`.
- Sonde console réutilisable : `console_probe2.py` (pty ; wake → `login:` → `root` → pas de mot de
  passe → shell ; exécution de commandes synchronisée par sentinelle ; envoyée à Dom0 via stdin, aucun
  fichier laissé sur l'appliance). Remplace `console_probe.py` / `probe-sysusb.sh` (méthode fautive).
- Code source (repo local, lecture seule) : `python/lib/src/safecor/_sys_usb_controller.py` (boot path
  L1316-1422, supervisor L1461-1529, reconcile L1555-1673, `__check_direct_mount_ready` L1675-1704,
  `sftp_channel_alive` L384-410, `start_sftp_channel` L610-704), `_direct_mount_manager.py` (`__log`
  L141-151, `__disabled`/`__do_work` L395-449), `_restart_monitor.py`,
  `setup/packages/safecor/safecor-sys-usb/{safecor-sys-usb-controller.py,safecor-sys-usb-controller.initd,safecor-sys-usb.post-install}`,
  `setup/packages/safecor/safecor-domu-base/{init/direct-mount.initd,scripts/start-direct-mount.py,scripts/setup-vchan.sh}`.

## 10. Connaissance réutilisable proposée au Memory Manager
- **Procédure de diagnostic** « composant MQTT figé en starting » : vérifier d'abord l'état rétentionné
  (`mosquitto_sub -C 1`), puis la timeline dans `messages.log` (bus autoritaire, timestamps = heure
  réelle Dom0), puis compter les publications de l'état et les lignes READY du supervisor, puis
  vérifier l'absence de trafic sur les topics aval. Discriminer « publisher mort » vs « bus en panne »
  en observant si d'autres topics circulent.
- **Procédure d'accès console DomU (validée)** : via Dom0, `xenconsole <domid>` piloté par un script
  pty (`console_probe2.py`) : envoyer CR → attendre `login:` → envoyer `root` → **pas d'invite de
  mot de passe** (root sans mot de passe sur tous les DomU) → shell. Exécuter les commandes avec une
  synchronisation par sentinelle et un timeout par commande. Ne PAS utiliser de timers fixes sans flux
  de login (cause de l'erreur « login bloquée »). Passer le script via stdin (`sudo python3 - <domid>`)
  pour ne rien laisser sur l'appliance. Vérifier l'absence de `xenconsole` orphelin (`ps` sur Dom0).
- **Méthode « processus mort vs hung » sur un DomU** : comparer le pidfile openrc à `/proc/<pid>`,
  `rc-service <svc> status` (« crashed » = pidfile présent, processus absent), déconnexion du client
  MQTT dans le syslog du DomU. Triplet convergent = MORT.
- **Piège horloge** : ne pas se fier aux champs `datetime` embarqués des DomU ni à syslog-ng Dom0
  (décalage ~1 h) ; utiliser les timestamps externes de `messages.log`, validés par calcul d'uptime.
- **Artefact openrc « crashed »** pour les services Python bloquants (`run()`) via pidfile : ne pas
  conclure à une mort réelle sans preuve — mais à l'inverse, un `status: crashed` + pidfile orphelin
  EST une preuve de mort pour un service non bloquant (cas du contrôleur sys-usb).
- **Lacune forensique structurelle** : initd sans capture stderr + syslog DomU non centralisé + pas de
  core dumps ⇒ cause d'arrêt d'un démon DomU non identifiable a posteriori. Correctif prioritaire :
  capturer stderr/stdout du contrôleur (`--errfile` ou redirection) et centraliser les syslog DomU.
