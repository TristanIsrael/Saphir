::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 7. Durcissement, intégrité et gestion des droits

## 7.1 Référentiel de durcissement

Le durcissement du socle s'appuie sur le guide de recommandations de sécurité relatives à un système GNU/Linux publié par l'ANSSI (cyber.gouv.fr). Les règles suivantes, identifiées par leur référence dans ce guide, sont mises en œuvre :

- Démarrage sécurisé UEFI activé (R3) ; démarrage mesuré activé (R3) ; mot de passe du chargeur d'amorçage (R5) ; protection des paramètres de ligne de commande du noyau et de l'initramfs (R6).
- Protections processeur : L1TF (R8), page poisoning (R8), Page Table Isolation (R8), désactivation de la fusion des caches slab (R8), vérification des caches slab (R8), atténuation Spectre v4 / Speculative Store Bypass (R8), atténuation Spectre v2 / Branch Target Injection (R8), Microarchitectural Data Sampling (R8), panique noyau sur erreur Machine Check (R8), randomisation de l'allocateur de pages (R8).
- Maîtrise des modules noyau : chargement automatique interdit (R9), liste des modules autorisés et blocage du chargement (R10).
- Activation et configuration du LSM Yama (R11) ; désactivation d'IPv6 (R13) ; configuration des systèmes de fichiers (R14).
- Options de compilation renforcées du noyau : gestion mémoire (R15), structures de données (R16), allocateur mémoire (R17), gestion des modules (R18), événements anormaux (R19), primitives de sécurité (R20), plugins du compilateur (R21), pile réseau (R22), comportements divers (R23), options spécifiques x86_64 (R25).
- Partitionnement recommandé (R28) ; restriction d'accès à /boot (R29).
- Comptes de service non privilégiés (R34) ; modification de l'UMASK par défaut (R36) ; suppression du compte d'administration hors mode de débogage (R38) ; suppression de sudo hors mode de débogage (R38) ; configuration sudo restreinte (R39).
- Profils de sécurité AppArmor activés (R45) ; restriction d'accès aux répertoires sensibles (R50) ; restriction d'accès aux sockets et tubes nommés (R52) ; sticky bit sur les répertoires inscriptibles (R54) ; séparation des fichiers temporaires par processus (R55).
- Système de journalisation (syslog) mis en place (R71) ; scellement et vérification de l'intégrité des fichiers (R78) ; protection de la base de scellés (R79).

L'ensemble de ces règles est mis en œuvre par le paquet « safecor-hardening » du socle.

## 7.2 Modèle de droits et cloisonnement des services

Les services s'exécutent avec un compte utilisateur normal, sans privilège : le compte « root » n'est jamais utilisé, ni pour un service ni pour une application du système. Chaque service est associé à son propre utilisateur et appartient au groupe « safecor ».

Les fichiers de configuration d'un service, ainsi que les fichiers qu'il crée, appartiennent à son utilisateur dédié. Les fichiers auxquels il doit accéder sans en être propriétaire lui sont accessibles dès lors qu'ils appartiennent au groupe « safecor ».

- Un service n'est pas autorisé à lister, lire ou modifier les fichiers de configuration d'un autre 

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

- service.
- Un service n'est pas autorisé à lister, lire ou modifier les fichiers de configuration du système d'exploitation.

Ces règles s'appliquent au Domain0, aux domaines pilotes et aux domaines utilisateurs. Les concepteurs de produits sont encouragés à les respecter afin d'éviter toute fuite au sein du système. Le contenu partagé (stockage) est accessible en lecture/écriture aux utilisateurs appartenant au groupe « safecor », ajouté au domaine par le paquet « safecor-domu-base ».

## 7.3 Analyse du cycle de vie des données (rémanence)

Ce chapitre étudie la possibilité d’une persistance de données dans le système après son extinction et l’éventualité d’une extraction de données protégées hors du système.

Pour rappel, la séquence de démarrage est la suivante :

1 – Démarrage depuis une image disque.

L’image disque contient les noyaux Linux (Xen et Linux standard), une image disque de démarrage (initramfs) et des paquets d’installation officiels signés.

2 – Installation du système en mémoire

Lorsque le système démarre il crée plusieurs machines virtuelles, dont au minimum Dom0 et une ou plusieurs machines virtuelles métier, éventuellement sys-usb si définit dans la configuration. Dans tous les cas, les paquets d’installation sont installés en mémoire et non sur le disque.

3 – Données temporaires

Certains Domaines peuvent démarrer avec un ou plusieurs disques virtuels : `swap` et/ou `/tmp`. Ces disques sont créés à la volée au démarrage du Domaine et sont détruits lorsque le Domaine est détruit, lors de l’extinction du système ou lors du redémarrage du Domaine.

Dans l’hypothèse où des données étaient partiellement stockées dans les disques swap et temporaire, ces données seraient supprimées définitivement à la fermeture du système. Amélioration prévue : chiffrer les disques virtuels avec une clé volatile pour éviter que les disques soient réutilisables en cas d’erreur lors de la suppression.

4 – Lecture du support de stockage

Lors de la lecture sur le support de stockage, les données sont transférées directement depuis le support vers le stockage local en utilisant un protocole de transfert de fichiers. Aucun fichier temporaire n’est créé et les données ne sont pas conservées en mémoire. Les données sont transférées entre deux Domaines uniquement (le Domaine de lecture *sys-usb* et le Dom0 contenant le fichier de stockage) en utilisant une mémoire partagée exclusive à ces deux Domaines.

Pour exfiltrer des données depuis le support de stockage externe, il faudrait que l’attaquant prenne possession du Domaine sys-usb ou du Dom0 depuis un autre Domaine. Pour ce faire il lui faudrait disposer d’une interface de contrôle, hors le système n’est contrôlable qu’en mode Debug via une interface tty série.

5 – Stockage local

Si des fichiers sont lus depuis un support de stockage externe, ils sont copiés dans le stockage local. La création du stockage local est réalisée par le Dom0 lors du démarrage du système. Concrètement il s’agit 

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

d’un fichier de données brut et chiffré dont la clé est générée aléatoirement pendant la séquence de démarrage et n’est jamais conservée. Le fichier est détruit lors de l’extinction du système.

Dans l’hypothèse où le fichier de données du stockage local n’était pas correctement supprimé lors de l’extinction, ou si ce fichier était exfiltré, il ne serait pas exploitable dans la mesure où les clés de chiffrement sont inconnues de l’attaquant et introuvables sur le système.

6 – Installation dynamique d’une charge utile d’attaque

L’installation d’une charge utile permettant une attaque ultérieure ou une exfiltration différée des données du système supposerait que la charge utile puisse être installée dans le Dom0 ou dans le Domaine *sys-usb*.

Les Domaines *Dom0* et *sys-usb* sont recréés en mémoire à chaque démarrage du système, ce qui signifie qu’une charge utile installée dans un de ces Domaines ne pourrait persister dans le système au-delà de son redémarrage.

7 – Installation d’une charge utile par modification d’un paquet d’installation

L’installation d’une charge utile persistante supposerait la modification d’un des paquets d’installation du système. Ce paquet d’installation modifié permettrait à l’attaquant de modifier le comportement d’un composant ou d’ouvrir une brèche dans le système.

Les paquets d’installation du système sont signés avec une paire de clés dont l’une est la propriété du mainteneur du dépôt de binaires concerné (Alpine Linux, Safecor, le produit). Une falsification d’un paquet d’installation suppose soit de falsifier la clé de chiffrement du dépôt (officiel ou local), soit de falsifier la signature du paquet d’installation.

La falsification de la clé d’un dépôt empêchera l’installation des paquets qui ne seront pas signés avec cette clé, cette attaque suppose de falsifier tous les paquets d’un dépôt. L’installation d’un paquet signé avec la mauvaise clé n’est pas permise au sein d’un système Alpine Linux.
