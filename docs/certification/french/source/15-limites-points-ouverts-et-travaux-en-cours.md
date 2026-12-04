::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 15. Limites, points ouverts et travaux en cours

Cette section recense, de manière transparente, les éléments identifiés comme non finalisés, non disponibles ou nécessitant un examen complémentaire de la part de l'autorité d'homologation. Elle est établie à partir des mentions explicites portées par les auteurs dans la documentation technique source.

| Sujet | État constaté |
| --- | --- |
| Domaine sys-net | Non implémenté à ce jour (voir §5.4). Le poste ne dispose donc pas, dans l'état actuel, d'un domaine dédié à l'isolation des interfaces réseau ; ceci doit être pris en compte dans l'analyse de risques si le déploiement cible prévoit une connexion réseau du poste. |
| Analyse du cycle de vie des données (rémanence) | Chapitre explicitement signalé « à compléter » dans la documentation source (voir §7.3) : fichiers créés en cours d'usage, fichiers lus depuis un support externe, données en mémoire, secrets embarqués. |
| Architecture ARM64 | Support en cours de développement (« work in progress ») ; seule l'architecture x86 64 bits est actuellement prise en charge en production. |
| Support réseau du protocole applicatif | Le protocole de messagerie interne (MQTT/9P) est décrit et stabilisé pour les échanges inter-domaines ; son usage au travers d'un futur domaine sys-net n'est pas encore spécifié. |
| Liaison directe inter-domaines | Il n'existe actuellement aucune connexion directe entre domaines pour l'échange de fichiers ; seul le stockage local partagé (chiffré, éphémère) permet cet échange. Une liaison directe configurable est à l'étude. |
| Documentation de l'API Python historique | Une page de documentation antérieure est explicitement signalée comme obsolète dans le wiki source ; l'API de référence à jour doit être utilisée en lieu et place (documentation générée, voir §16). |
| Licence ESET | Le produit SAPHIR intègre un connecteur vers le moteur ESET, mais la licence utilisateur finale de ce composant propriétaire n'est pas fournie avec le produit et doit être acquise séparément par l'organisation déployant SAPHIR. |
| Compatibilité matérielle non validée | Certaines références matérielles (par exemple GETAC T800 G2 et UX10 G2) sont documentées comme compatibles par construction mais non encore validées par un test de compatibilité effectif |
| Mise à jour du parc | Le socle étant sans état par conception, la mise à jour d'un poste s'effectue aujourd'hui par réinstallation. Une mise à jour à distance (OTA) est envisagée mais non disponible à ce jour. |
| Infrastructure de support | La page de documentation dédiée à l'infrastructure de déploiement est explicitement signalée par ses auteurs comme non à jour ; les éléments présentés au §10 devront être revalidés avant tout déploiement en environnement réel. |

Ces éléments ne remettent pas en cause les principes structurants de la sécurité du socle (isolation, rupture de protocole, absence d'état), mais doivent être pris en compte par l'autorité d'homologation dans la définition du périmètre homologué, des mesures compensatoires éventuelles, et des conditions d'emploi du produit (par exemple : interdiction de connexion réseau du poste tant que le domaine sys-net n'est pas disponible ou blacklist du bus PCI).
