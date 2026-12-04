::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 9. Journalisation, supervision et diagnostic

## 9.1 Journalisation

La journalisation s'opère à deux niveaux :

- système d'exploitation : les services consignent les événements dans « /var/log/safecor/system.log » via le mécanisme syslog ;
- applicatif métier : les applications et la plateforme génèrent des événements liés au fonctionnement du produit et les transmettent via le bus de messagerie.

La journalisation applicative peut être réalisée par trois canaux : les messages système sur les rubriques MQTT « system/events/# », l'API (classe utilitaire de journalisation), ou syslog-ng via le paquet « safecor-syslog ».

Les événements sont classés par niveau de sévérité : « debug » (information de débogage), « info » (information générale), « warn » (avertissement), « error » (erreur logicielle affectant seulement une partie des fonctions du système), « critical » (erreur logicielle ou matérielle empêchant le fonctionnement du système). La plateforme enregistre automatiquement tous les événements de niveau égal ou supérieur au niveau configuré (« info » par défaut) dans un fichier pouvant être copié ou téléchargé à la demande.

## 9.2 Supervision

Les composants (ou modules) peuvent être supervisés par interrogation de leur état ou par écoute des notifications de changement d'état, via l'API. Les capteurs de la plateforme (niveau de batterie, source d'énergie, etc.) sont surveillés et leur état est notifié par la messagerie.

## 9.3 Débogage

L'activation du mode de débogage se fait par l'ajout du paramètre « debug=on » à la ligne de commande du noyau (fichier « /etc/default/grub »). Le canal de débogage principal utilise le port série RS-232 du système lorsqu'il en dispose, ou un périphérique USB-série reconnu par le noyau embarqué dans le domaine « sys-usb ».

Le mode de débogage donne notamment accès à une console série (identifiants de connexion : 9 600 bps, 8 bits, sans parité, 1 bit d'arrêt), à une session utilisateur, ainsi qu'à des scripts de consultation des messages échangés sur le bus MQTT.

Le mode de débogage, et les comptes/privilèges associés (compte d'administration, sudo), ne sont disponibles que si ce mode est explicitement activé ; en exploitation normale, ces éléments sont supprimés (voir règles R38/R39 du durcissement, §7.1).
