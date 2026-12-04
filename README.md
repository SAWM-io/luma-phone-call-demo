# Luma · Test d’appel téléphonique avec la mémoire liquide de Basira

Luma est une agente vocale de SAWM qui simule un appel téléphonique en français sur Mac. L’expérience teste une question simple : après une coupure, Luma peut-elle reconnaître la voix de la personne qui décroche et reprendre la question restée ouverte ? Le scénario est un suivi de vente autour d’une lampe de bureau fictive à 49 € TTC. Tout l’appel se déroule dans le navigateur.

## Essayer la reprise après coupure

1. Lancez la démo en suivant le [guide d’installation](INSTALLATION.md). Dans le téléphone, cliquez sur **Faire sonner**, donnez votre accord pour l’empreinte vocale et décrochez. Autorisez le microphone du navigateur.
2. Parlez normalement. Par exemple, dites « Je cherche une lampe pour dessiner le soir. Combien de temps tient la batterie ? ». Au premier appel, Luma cumule environ trois secondes de parole utilisable pour que Basira puisse inscrire la voix. L’interface indique quand l’empreinte est enregistrée.
3. Cliquez sur **Couper la ligne**, puis décrochez au rappel. Parlez à nouveau. Une fois la voix reconnue, demandez « On en était où ? ». Le résultat attendu est une reprise de votre usage ou de votre question sur l’autonomie.
4. Pour tester un changement d’interlocuteur, faites décrocher une autre personne avec son accord. Elle peut se présenter et discuter avec Luma. Les détails du premier appel restent réservés au contact reconnu. **Terminer l’appel** met fin à l’essai.

Sur un poste neuf, le contact d’exemple s’appelle Camille. Pour utiliser un autre prénom, définissez `SAWM_APPEL_CONTACT` avant le premier lancement. Une ligne déjà inscrite conserve son destinataire. Pour créer un poste d’essai distinct sur le même Mac, indiquez un nouveau dossier dans `SAWM_APPEL_ETAT` avant de démarrer le serveur.

## Comment Luma retrouve le fil

Le poste désigne le contact attendu. Basira compare un extrait de la nouvelle voix à l’empreinte inscrite pour ce contact. Le prénom et le fait de décrocher sur la même ligne ne suffisent pas à ouvrir son historique. Une salutation très courte peut demander quelques mots supplémentaires.

Après reconnaissance, Luma peut s’appuyer sur les tours précédents et les souvenirs pertinents renvoyés par la mémoire liquide de Basira. DeepSeek Flash formule la réponse en tenant compte de la question du moment. Luma peut reprendre une objection commerciale, vérifier une préférence qui a changé ou respecter un refus. Elle s’interrompt quand l’appelant reprend la parole. Lorsqu’une réponse tarde, elle peut dire « Hmm… » ou « Une seconde… ».

## Voix et données de l’essai

La transcription française utilise Apple Speech sur le Mac et la synthèse vocale utilise Kokoro. Avec l’accord de l’appelant, Basira reçoit les extraits de voix nécessaires à l’inscription et à la comparaison. Basira conserve aussi les échanges écrits du profil. DeepSeek reçoit le texte et le contexte utiles à la réponse. Les clés d’accès se configurent sur la machine qui lance l’essai.

Le bouton **Supprimer mon empreinte de Basira** retire l’empreinte, efface la copie locale de la conversation et coupe le lien avec les souvenirs. L’historique écrit déjà déposé dans Basira a un cycle de conservation distinct.

Le dépôt inclut le SDK Python Basira utilisé par la démo, le module d’état affectif partagé avec les expériences de personnages de SAWM, les sources de l’interface et les tests. Le guide d’installation indique comment rejouer les vérifications.

## Résultats conservés

Dans un essai à voix synthétique, Luma a retrouvé au deuxième appel le détail des aquarelles violettes et l’a utilisé pour conseiller un éclairage. Ce détail figurait dans le rappel Basira, tandis que la nouvelle question et l’historique transmis au modèle ne le contenaient pas. Le compte rendu donne les temps mesurés pour la reconnaissance vocale, le rappel du souvenir et la synthèse de la réponse. [Essai de reprise de la version 5](essais/reprise-apres-coupure-v5.json)

Un second compte rendu montre la reconnaissance d’une même voix sur deux phrases différentes, puis la réponse « unknown » après la suppression de l’empreinte. [Essai d’inscription et d’oubli](essais/verification-vocale.json)
