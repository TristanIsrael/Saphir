::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 14. Démarche qualité et tests

## 14.1 Tests unitaires

Le code source Python (bibliothèque de l'API et une partie des scripts du cœur du socle) est couvert par des tests unitaires, exécutés dans un environnement Python sur Alpine Linux. La chaîne de vérification comprend : le contrôle de mise en forme du code (black), l'analyse statique (ruff), la vérification de typage (mypy), l'exécution des tests unitaires avec calcul de couverture (module « coverage »), avec un seuil minimal de couverture de 80 %.

## 14.2 Tests fonctionnels et de non-régression

Une application de tests fonctionnels et de non-régression, distribuée sous forme d'image ISO amorçable indépendante, permet d'exécuter un plan de test sur un système pleinement compatible. Les scénarios couvrent notamment la lecture de supports multi-partitions (par exemple FAT et exFAT, ou exFAT et NTFS) et le montage de fichiers image ou d'archives (ISO, .zip, .tar.bz2, .7z).
