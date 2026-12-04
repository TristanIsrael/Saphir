::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 6. Architecture du produit SAPHIR sur le socle SAFECOR

SAPHIR bénéficie intégralement de la stratégie de sécurité, des règles de conception et de l'architecture du socle SAFECOR décrites aux §3 à §5. Les composants métier spécifiques à SAPHIR sont déployés sous forme de domaines utilisateurs (DomU), selon le principe « une fonction par domaine » recommandé pour l'intégration sur SAFECOR (voir §8).

![Figure 4 — Architecture applicative de SAPHIR](images/figure-4-architecture-applicative-de-saphir.png)

## 6.1 saphir-gui

Interface utilisateur principale, elle contient l'interface graphique (GUI) et le contrôleur des composants d'analyse.

| Catégorie | Élément | Détail |
| --- | --- | --- |
| Interfaces | Messagerie | Protocole de messagerie textuel de SAFECOR, basé sur MQTT (voir §5 et §9). |
| Interfaces | Affichage | Affichage virtuel fourni par SAFECOR (voir §5.8). |
| Socle logiciel | GUI | Interface graphique basée sur Qt (PySide6) et Python. |

## 6.2 saphir-viewer

Interface utilisateur secondaire présentant à l'utilisateur un navigateur de fichiers listant les fichiers 

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

prévisualisables présents sur le support analysé. Lorsque l'utilisateur sélectionne un fichier, celui-ci est chargé et affiché à l'écran.

| Catégorie | Élément | Détail |
| --- | --- | --- |
| Interfaces | Messagerie | Protocole de messagerie textuel de SAFECOR, basé sur MQTT. |
| Interfaces | Affichage | Affichage virtuel de SAFECOR. |
| Interfaces | Dépôt | Stockage temporaire de SAFECOR (voir §5.6). |
| Socle logiciel | GUI | Interface graphique basée sur Qt (PySide6) et Python. |
| Socle logiciel | Convertisseurs | Les fichiers bureautiques (tableur, texte, présentation, etc.) sont convertis en images par LibreOffice ; les fichiers multimédia (image, audio, vidéo) sont traités directement par Qt. |

La prévisualisation constitue, par nature, un traitement de données non fiables (fichiers issus d'un support externe non encore validé). Ce composant est donc isolé dans son propre domaine, conformément au principe d'isolation du socle (voir §4.1), ce qui limite l'impact d'un éventuel fichier malveillant exploitant une vulnérabilité d'un visualiseur ou d'un convertisseur.

## 6.3 av-clamav

Composant dédié à l'analyse antivirale par le moteur ClamAV (version « vanilla », non modifiée).

| Catégorie | Élément | Détail |
| --- | --- | --- |
| Interfaces | Messagerie | Protocole de messagerie textuel de SAFECOR, basé sur MQTT. |
| Interfaces | Dépôt | Stockage temporaire de SAFECOR. |
| Socle logiciel | Antivirus | ClamAV « vanilla ». |

## 6.4 av-eset

Composant dédié à l'analyse antivirale par le moteur ESET.

| Catégorie | Élément | Détail |
| --- | --- | --- |
| Interfaces | Messagerie | Protocole de messagerie textuel de SAFECOR, basé sur MQTT. |
| Interfaces | Dépôt | Stockage temporaire de SAFECOR. |
| Socle logiciel | Antivirus | ESET « vanilla », empaqueté pour Ubuntu. |
| Socle logiciel | Environnement virtualisé | Conteneur LXC Debian : ESET étant lié à la glibc et Alpine Linux ne fournissant que MUSL, un environnement Debian est embarqué dans le domaine utilisateur et ESET y est installé. |

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

## 6.5 Analyse du bénéfice sécurité de la double analyse antivirale

Le recours à deux moteurs antivirus indépendants (ClamAV et ESET), exécutés dans des domaines distincts et isolés, permet de réduire le risque de faux négatif propre à un moteur unique, sans introduire de dépendance croisée entre les deux moteurs : une défaillance ou un contournement visant l'un des deux moteurs n'affecte pas le second, chacun étant hébergé dans un domaine isolé communiquant uniquement par le protocole de messagerie du socle.

Seuls les fichiers reconnus sains par les deux moteurs sont proposés à la copie vers le support de destination (voir §2.2).
