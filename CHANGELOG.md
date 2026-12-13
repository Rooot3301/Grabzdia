# Nouveautés de Grabzdia

Ce fichier est la source des nouveautés affichées dans l'application : la
fenêtre de mise à jour reprend la section de la version proposée, et la
fenêtre « Quoi de neuf » celle de la version installée. Une section par
version publiée (`## 1.3.0`, `## 1.3.0-evo.5`), écrite pour les utilisateurs.
La publication d'une release échoue si sa section manque.

## 1.3.1-evo.1

### Coulisses

- Grabzdia garde désormais, sur votre ordinateur uniquement, le compte de vos
  téléchargements de l'année, sans limite de taille : le récap 2027 pourra
  couvrir l'année entière, même si l'historique est vidé ou plafonné. Rien
  n'est envoyé nulle part.

## 1.3.0

### Nouveautés

- **Télécharger un extrait** : indiquez un début et une fin, seul ce passage
  est téléchargé. Idéal pour ne garder que quelques minutes d'une longue VOD.
- **Conversion automatique** après le téléchargement, avec deux préréglages :
  *Montage* (H.264, prêt pour Premiere et DaVinci) et *Compacte* (H.265, des
  fichiers plus légers). La carte graphique est utilisée quand c'est possible.
- **« Ouvrir le dossier » sélectionne le fichier** dans l'Explorateur, depuis
  la file, l'Accueil et l'Historique.
- **Votre année 2026 sur Grabzdia** : un récap de vos téléchargements, à revoir
  depuis l'Accueil jusqu'au 31 janvier.
- **Nouveau logo**, dans l'application, l'icône et l'installateur.
- **Quoi de neuf** : les nouveautés s'affichent dans la fenêtre de mise à jour,
  puis une fois au premier lancement de chaque nouvelle version.

### Corrections

- Un téléchargement qui ne peut pas démarrer échoue proprement, et la file
  passe au suivant au lieu de se bloquer.
- Plus de doublon dans l'historique après une erreur ou une annulation.
- Avec le réglage « Éviter de télécharger deux fois le même média », une
  vidéo déjà téléchargée s'affiche « Déjà téléchargé », avec la marche à
  suivre pour la retélécharger.
- Changer l'URL efface l'analyse précédente : impossible de télécharger
  l'ancienne vidéo par erreur.
- Une vidéo encore en attente peut être annulée.
- Une analyse qui échoue n'affiche plus deux messages d'erreur.
- L'aperçu n'affiche plus la miniature de la vidéo précédente.
- La fenêtre de mise à jour attend que les fenêtres du démarrage soient
  fermées au lieu de s'ouvrir par-dessus.
- Accueil : lignes alignées, titres trop longs terminés par « … », et la liste
  défile quand la fenêtre est petite.

## 1.3.0-evo.6

Dernière beta avant la 1.3.0 : elle contient tout ce qui sortira en version
stable.

### Corrections

- La fenêtre de mise à jour attend que les fenêtres du démarrage (accueil,
  récap 2026, « Quoi de neuf ») soient fermées au lieu de s'ouvrir
  par-dessus.

## 1.3.0-evo.5

### Nouveautés

- **Les vraies nouveautés dans la fenêtre de mise à jour**, au lieu d'un
  simple lien vers GitHub.
- **Quoi de neuf** : cette fenêtre s'affiche une fois au premier lancement de
  chaque nouvelle version.

### Corrections

- Un téléchargement qui ne peut pas démarrer (yt-dlp absent ou bloqué)
  échoue proprement, et la file passe au suivant. Avec une longue file,
  l'application pouvait planter.
- Plus de doublon ni de ligne fantôme dans l'historique après une erreur ou
  une annulation.
- Avec le réglage « Éviter de télécharger deux fois le même média », une
  vidéo déjà téléchargée s'affiche « Déjà téléchargé » au lieu d'un faux
  « Terminé » sans fichier, avec la marche à suivre pour la retélécharger.
  « Relancer » suit la valeur actuelle de ce réglage.
- Changer l'URL efface l'analyse précédente, et coller une autre URL pendant
  une analyse ne mélange plus les deux vidéos.
- Une vidéo encore en attente peut être annulée, et ne repart pas au
  lancement suivant.
- Une analyse qui échoue n'affiche plus deux messages d'erreur.
- Le récap 2026 ne compte plus les vidéos « Déjà téléchargé ».
- La barre d'état affiche le statut en français.
