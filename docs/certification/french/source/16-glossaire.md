::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 16. Glossaire

| Terme | Définition |
| --- | --- |
| APK / APKBUILD | Format et système de paquet de la distribution Alpine Linux. |
| apkovl | Fichier de sauvegarde locale Alpine (« Alpine local backup ») utilisé pour véhiculer la configuration d'un domaine à son démarrage. |
| Proxy | Un proxy est un composant d’une architecture dont le rôle est d’assurer un filtrage et une redistribution des données entre certains composants du système. |
| 9p | Le protocole 9p est un protocole de fichiers interne à XEN qui implémente une partie du protocole Plan 9 de Bell Labs. Les données sont transmises au travers du XenBus. |
| Ring buffers et XenBus | **Les données échangées entre Domaines** (paquets réseau, blocs de disque) transitent par des **ring buffers** partagés en mémoire. Le Xenbus permet aux Domaines de négocier les adresses de mémoire partagée. |
| DMI | Desktop Management Interface — interface standardisée exposant les informations d'identification d'un poste matériel (fabricant, modèle, numéro de série). |
| Dom0 / Domain0 | Domaine privilégié de l'hyperviseur XEN, responsable de l'orchestration des autres domaines et de l'accès au matériel. |
| DomD (Domaine pilote) | Domaine spécialisé dédié à la gestion d'une ressource matérielle spécifique (GPU, USB, réseau). |
| DomU | Domaine utilisateur, machine virtuelle non privilégiée hébergeant un composant métier ou un domaine pilote. |
| glibc | Bibliothèque standard de fonctions (API) de Linux utilisée sur les systèmes d’exploitation grand public tels que Debian, Redhat, etc |
| IOMMU (VT-d / AMD-Vi) | Unité de gestion mémoire d'entrées-sorties permettant l'isolation des périphériques PCI passthrough vis-à-vis des machines virtuelles. |
| LUKS | Linux Unified Key Setup — format de chiffrement de disque utilisé pour le stockage local partagé (voir §5.6). |
| LXC | LXC (Linux Containers) est une solution de virtualisation au niveau du système d'exploitation qui permet d'exécuter plusieurs systèmes isolés (conteneurs) sur un même noyau Linux en partageant les ressources hôte. Dans Safecor c’est une méthode d’encapsulation d’un système d’exploitation hétérogène. |
| MQTT | Protocole standard de messagerie publication/abonnement utilisé pour les échanges inter-domaines. |
| MUSL | Bibliothèque standard de fonctions (API) de Linux utilisée par des systèmes d’exploitation légers orientés sécurité tels qu’Arch Linux et Alpine Linux. |
| Passthrough | Le passthrough est une technique de virtualisation d’un périphérique physique permettant d’en donner le contrôle exclusif à un Domaine particulier. Ce faisant, le reste du système n’y a plus accès. Le Domaine concerné devient alors un Driver Domain. |
| PCI passthrough | Mécanisme permettant d'attribuer directement un périphérique PCI physique à une machine virtuelle. |
| pvchannel | Canal de données série interne à XEN et utilisant les ring buffers pour transférer les données entre deux Domaines. |
| Rupture de protocole | Principe de sécurité consistant à confiner un protocole potentiellement dangereux (USB, réseau) dans un domaine isolé et à ne faire transiter vers le reste du système qu'un protocole interne simple et maîtrisé. |
| sheep-dip / station blanche | Poste dédié à l'analyse et à la décontamination de supports amovibles avant leur introduction dans un système d'information. |
| Stateless (sans état) | Caractéristique d'un système ne conservant aucune donnée persistante entre deux démarrages, chaque domaine étant recréé intégralement à chaque démarrage. |
| Topologie (topology.json) | Fichier de description déclarative de la configuration matérielle et logicielle d'un système bâti sur SAFECOR. |
| XEN | Hyperviseur de type 1 (bare-metal) utilisé par le socle SAFECOR pour la virtualisation et l'isolation des domaines. |
| XenBus | Bus de communication interne de l'hyperviseur XEN entre le Dom0 et les domaines invités. |

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::
