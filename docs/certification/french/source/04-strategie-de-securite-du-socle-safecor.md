::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 4. Stratégie de sécurité du socle SAFECOR

La sécurité du socle repose sur quatre principes fondateurs, appliqués de façon homogène à l'ensemble des composants du système.

## 4.1 Isolation / cloisonnement

Les composants du système sont séparés les uns des autres : chacun appartient à sa propre machine virtuelle et n'a aucun contact direct avec les autres composants. Une menace ne peut donc pas se propager à l'ensemble du système.

## 4.2 Moindre privilège

Chaque domaine dispose uniquement des ressources nécessaires à sa mission. Les périphériques physiques sont attribués exclusivement au domain qui en a besoin. De plus, les comptes d’utilisateurs mis en œuvre pour les services et l’accès aux ressources sont tous non-privilégiés.

## 4.3 Séparation des niveaux de confiance

Les composants sont répartis selon le niveau de confiance qui peut leur être accordé. Les composants exposés à des données provenant d’environnements non maîtrisés (réseau, USB, fichiers utilisateurs, moteurs antivirus, visionneuse documentaire…) sont exécutés dans des domaines distincts des composants assurant les fonctions de pilotage. Cette séparation évite qu’un composant manipulant des données potentiellement malveillantes puisse accéder directement aux composants décisionnels.

## 4.4 Rupture de protocole

La communication entre composants utilise un protocole de données très simple, présentant une surface d'attaque réduite. Une attaque provenant de l'extérieur du système ne peut pas se propager à l'intérieur via TCP/IP ou USB, ces protocoles étant confinés dans leurs composants respectifs (sys-usb, sys-net…), le flux de données interne empruntant un protocole et un canal distincts.

## 4.5 Collaboration

Les composants du système qui n'ont pas besoin de manipuler des fichiers ou des données externes n'y ont pas accès. Ils collaborent avec d'autres composants pour obtenir l'information ou la donnée nécessaire, ce qui réduit le risque de contamination du cœur du système.

## 4.6 Simplicité

L'architecture du socle est volontairement simple ; cette simplicité limite les faiblesses de configuration ou de conception susceptibles d'être exploitées par une menace. Il s'agit d'une règle de conception majeure (voir §3.2).

## 4.7 Caractère volatile et sans état des domaines

Conformément à la règle de conception « système sans état », un domaine (machine virtuelle) n'existe qu'en mémoire, pour la durée de fonctionnement du système, et est recréé intégralement à chaque démarrage. Le produit construit sur SAFECOR ne peut modifier aucun des composants du socle, y compris le Domain0, sys-usb et sys-net.
