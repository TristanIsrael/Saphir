::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 12. Prérequis matériels et compatibilité

## 12.1 Prérequis techniques du socle

| Composant | Description | Obligatoire |
| --- | --- | --- |
| Processeur | Extensions de virtualisation (VT-x chez Intel) offrant un contexte virtualisé aux machines virtuelles pilotées par l'hyperviseur. | Oui |
| Processeur | Virtualisation des périphériques (VT-d chez Intel) offrant une isolation des périphériques du poste vis-à-vis des machines virtuelles. | Oui |
| Mémoire | 1 Go de RAM minimum ; 2 Go si une interface graphique et des périphériques USB sont utilisés (8 Go minimum pour SAPHIR, voir §2.4). | — |
| Disque | Non obligatoire : le système peut démarrer depuis le réseau (PXE), un DVD-ROM ou un support USB externe. | Non |

## 12.2 Synthèse des matériels testés

Le socle a fait l'objet de campagnes de compatibilité sur différents matériels. Le tableau suivant en présente une synthèse (compatibilité évaluée sur 5 niveaux) ; le détail des réglages spécifiques par modèle (paramètres noyau, réglages BIOS/UEFI) figure dans la documentation technique du socle et doit être vérifié pour tout nouveau matériel envisagé pour le déploiement de SAPHIR.

| Type | Fabricant | Modèle | IOMMU | Amorçage | Compatibilité |
| --- | --- | --- | --- | --- | --- |
| Ordinateur portable | Dell | Latitude E5510 | Oui | BIOS | ★★★★★ |
| Ordinateur portable | Dell | Precision M4800 | Non | UEFI | ★☆☆☆☆ |
| Ordinateur portable | Dell | Vostro V131 | Non | UEFI | ★☆☆☆☆ |
| Ordinateur de bureau | Dell | Optiplex 3020 | Non | BIOS | ★☆☆☆☆ |
| Tablette | Durabook | R8 | Oui | UEFI | ★★★★★ |
| Ordinateur portable | HP | ZBook 15 G3 | Oui | UEFI | ★★★★★ |
| Ordinateur portable | Panasonic | FZ-G1 | Oui | UEFI | ★★★★★ |
| Ordinateur de bureau | HP | Compaq 6300 Pro MT | Oui | — | ★★★★★ |
| Tablette | GETAC | T800 G2 | Oui | UEFI | ★★★★★ (non validé) |
| Tablette | GETAC | UX10 G2 | Oui | UEFI | ★★★★★ (non validé) |
| Téléphone | Fairphone | Fairphone 5 | Non | Android | ☆☆☆☆☆ |

L'absence d'IOMMU réduit l'isolation entre composants ; l'absence d'EPT réduit les performances de virtualisation. Ces deux points constituent des éléments d'appréciation importants pour le choix du matériel destiné à héberger une instance de SAPHIR en fonction du niveau de sécurité recherché.
