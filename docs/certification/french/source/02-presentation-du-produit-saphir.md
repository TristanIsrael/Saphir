# 2. Présentation du produit SAPHIR

## 2.1 Objectif fonctionnel

SAPHIR est une station blanche dont l'objet est de réduire les risques d'infection virale véhiculée par des supports de communication numérique (clé USB, CD-ROM, disque externe, etc.) avant leur introduction dans le système d'information d'une organisation.

Sa mise en œuvre au sein de l'organisation permet de réduire significativement le risque d'infection par un support externe et de sensibiliser les utilisateurs à l'hygiène numérique.

## 2.2 Fonctionnalités

- Sélection du disque et de la partition à analyser.
- Sélection des fichiers à analyser.
- Analyse de l'intégralité d'un support de stockage.
- Analyse de chaque fichier par deux moteurs antivirus indépendants : ClamAV et ESET (la licence d'utilisation finale d'ESET n'est pas fournie avec le produit).
- Copie exclusive des fichiers reconnus sains vers un support de destination.
- Génération d'un rapport d'analyse et d'un journal complet, copiés sur le support de destination.
- Interface graphique proposant trois thèmes (clair, sombre, basse visibilité).

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

- Nettoyage complet du système entre deux analyses (conséquence directe du caractère « stateless » du socle SAFECOR — voir §3.3).
- Prévisualisation sécurisée des fichiers présents sur le support analysé (si activé dans la configuration).

## 2.3 Facteurs de forme

SAPHIR est disponible sous deux formes matérielles : tablette durcie (par exemple Durabook R8) et micro-ordinateur portable ou de bureau. Le choix du facteur de forme n'a pas d'incidence sur l'architecture logicielle ou les mécanismes de sécurité décrits dans ce document ; seule la configuration matérielle (rotation d'écran, périphériques bloqués, etc.) est adaptée via le mécanisme de gestion de configuration (voir §7).

## 2.4 Prérequis matériels spécifiques à SAPHIR

Le matériel doit être compatible avec le socle SAFECOR (voir §6) et disposer d'un minimum de 8 Go de mémoire vive (10 Go si la fonctionnalité de prévisualisation de fichiers est activée).

## 2.5 Pile logicielle et licences

| Composant | Version | Licence | Objet | Périmètre |
| --- | --- | --- | --- | --- |
| Qt (PySide6) | 6.10 | GNU LGPLv3 | Interfaces graphiques | DomU |
| Python | 3.14 | PSF v2 et Zero-Clause BSD | Coeur de Safecor | Dom0, DomU |
| ESET | latest | Propriétaire | Analyse antivirale | DomU |
| ClamAV | latest | GNU GPLv2 | Analyse antivirale | DomU |
| Alpine Linux | 3.21 | Diverses | Système d’exploitation coeur | Dom0, DomU |
| Linux Debian | 13.5 | Diverses | Système d’exploitation conteneur ESET | DomU |
| XEN | 4.19.5 | BSD/GPLv2 | Hyperviseur |  |
| QEMU | 9.1.2 | GPLv2 ou 3 | Backend périphériques virtuels pour XEN | Dom0 |
| Seabios | 1.16.3 | GPLv2 | BIOS pour machines virtuelles | DomU |
| XOrg | 21.1.16 | MIT/X11 | Serveur X (affichage fenêtré) | Dom0, DomU |
| Mosquitto | 2.0.20 | EPL 2.0 | Serveur de messagerie | Dom0 |
| Libvirt | 10.9.0 | GPLv2 | Interface programmable pour XEN | Dom0 |
| ntfs-3g | 2026.2.25 | GPLv2 | Module noyau *userspace* pour NTFS | DomU |
| fuse3 | 3.16.2 | LGPLv2.1 | Module noyau *userspace* pour systèmes de fichier | DomU |
| eudev | 3.2.14 | GPLv2 | Interface de gestion des périphériques d’entrée | DomU |
| rsyslog | 8.2410.0 | GPLv2 | Serveur de journalisation | DomU |
| LXC | 6.0.2 | LGPL 2.1 | Service de conteneur léger Linux | DomU |
| libreoffice | 7.6.7.2 | LGPL 3.0 | Affichage de documents Office | DomU |
