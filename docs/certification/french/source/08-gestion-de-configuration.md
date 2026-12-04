::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 8. Gestion de configuration

Le socle met en œuvre un mécanisme de type « infrastructure as code » : la définition des caractéristiques techniques du système est déléguée, en tout ou partie, au concepteur du produit au moyen d'un fichier « topology.json ».

## 8.1 Contenu de la topologie

Le fichier de topologie permet notamment de :

- déclarer le nom du produit et d'autres informations ;
- activer ou désactiver le bus USB ;
- activer ou désactiver l'affichage graphique ;
- mettre en liste noire des périphériques PCI ;
- définir un paquet pour l'interface graphique et la mémoire qui lui est allouée ;
- faire pivoter l'écran ;
- définir l'allocation de processeur virtuel (vCPU) aux domaines ;
- déclarer les domaines métier, leur mémoire et le paquet à y installer ;
- définir des configurations spécifiques à certains matériels (voir §8.3).

Exemple de fichier de topologie :

```json
{
    "product": {
        "name": "My product",
        "splash_bgcolor": "#1ca9f7",
        "languages": [ "en", "fr" ],
        "default_language": "en"
    },
    "usb": {
        "use": 1
    },
    "pci": {
        "blacklist": [ "00:0d.0" ]
    },
    "screen": {
        "enabled": 1,
        "rotation": 90,
        "default_focus": "myapp-gui"
    },
    "vcpu": {
        "groups": {
            "group1": 0.8
        }
    },
    "business": {
        "domains": [
            {
                "name": "myapp-gui",
                "app-package": "myapp-gui",
                "memory": 4096,
                "vcpu_group": "group1",
                "temp_disk_size": 4096,
                "swap_size": 4096,
```

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

```text
                "has_gui": 1
            }
        ]
    },
}
```

## 8.2 Allocation des ressources (vCPU)

Les ressources CPU sont réparties selon des règles fixes : le Dom0 et sys-usb ne sont pas configurables et se partagent 15 % des vCPU (2 premiers vCPU du système, ou 1 seul si le système en compte moins de 4) ; les 75 % restants sont répartis entre les domaines système (sys-*) et les domaines métier (80 %, divisibles en groupes déclarés dans la section « vcpu.groups » de la topologie).

## 8.3 Gestion de configuration par matériel (multi-parc)

Pour un parc hétérogène (tablettes, ordinateurs de tailles d'écran diverses, orientation, désactivation de certains bus PCI pour des raisons de sécurité ou opérationnelles), le socle permet de définir des configurations associées à un type ou à une unité matérielle précise, identifiée par les informations DMI (Desktop Management Interface) fournies par le microprogramme (firmware) du poste :

```text
"configurations": [
    {
        "name": "Durabook R8",
        "identifier": {
            "sys_vendor": "Durabook",
            "product_name": "R8AA"
        },
        "settings": {
            "screen": {
                "rotation": 90
            },
            "pci": {
                "blacklist": "00:0d.0"
            }
        }
    }
]
```

| Champ DMI | Description |
| --- | --- |
| product_name | Modèle du poste. |
| product_serial | Numéro de série identifiant le type de poste. |
| product_sku | Référence produit (peut être vide). |
| product_uuid | Identifiant permettant de cibler une unité matérielle spécifique. |
| sys_vendor | Fabricant du poste. |

Un paramètre défini à la fois dans la topologie et sur la ligne de commande noyau (image ISO ou démarrage réseau) est résolu en faveur de la ligne de commande. En l'absence de configuration correspondant au poste, la configuration par défaut (paramètres hors section « configurations ») s'applique.

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

## 8.4 Configuration ad-hoc

Dans une certaine mesure il est possible de modifier certains comportements du système en agissant sur sa configuration lors de la phase de démarrage.

Certaines options peuvent être introduites lors du démarrage du système :

| debug=on | Active le mode de débogage (journalisation avancée) ainsi qu’une console d’administration sur le port série. |
| --- | --- |
| nosplash | Désactive l’écran de démarrage (splash screen) |
| no_autostart | Empêche le système de démarrer automatiquement et affiche la console en fin de démarrage. |

En plus de ces options intégrées à Safecor, il est possible de définir des options spécifiques à Saphir :

| viewer=on | Active l’interface de visualisation des fichiers contenus sur la clé. Si cette interface est activée, le niveau maximum de la station blanche sera DIFFUSION RESTREINTE. |
| --- | --- |
| database_validity | Permet de définir la durée de validité des bases antivirales (en jours). Au delà de cette limite, l’utilisation de la station blanche ne sera plus permise. La valeur -1 permet de désactiver ce contrôle. |
