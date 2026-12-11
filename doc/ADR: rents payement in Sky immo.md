
# ADR-xxx : Paiement des loyers dans Sky-immo



## Contexte

PropMS génère les factures de loyer à partir de l'échéancier de chaque bail et les enregistre dans ERPNext. Il n'encaisse rien. Son [README](https://github.com/Aakvatech-Limited/PropMS/) indique que le dépôt ne contient aucune intégration de passerelle de paiement, et qu'il faudrait un travail supplémentaire pour en proposer une.

Aujourd'hui, le locataire paie hors de l'application (espèces, virement, MoMo) et le gestionnaire enregistre chaque paiement dans l'interface d'administration. L'ADR principale de Sky-immo a renvoyé le paiement en ligne à plus tard, sur les mêmes données.

De son côté, l'application local_payments, développée pour nos sites, ajoute des moyens de paiement mobile camerounais (MTN MoMo, Orange Money, Nokash) aux passerelles de paiement standard de Frappe. Elle confirme chaque paiement auprès du fournisseur avant de solder le document payé.

Ajouter le paiement à Sky-immo doit tenir compte de quatre contraintes :

- L'argent du loyer appartient au bailleur et doit lui arriver directement. Sky n'est pas agent immobilier et n'encaisse pas pour le compte des bailleurs.
- Beaucoup de bailleurs sont des particuliers. Les agrégateurs de paiement demandent souvent des pièces d'entreprise (RCCM, NIU) qu'ils n'ont pas. Tous ne pourront donc pas ouvrir un compte d'encaissement.
- Les bailleurs reçoivent déjà souvent le loyer en main propre ou par transfert MoMo. Ils doivent pouvoir le signaler eux-mêmes, sans attendre le gestionnaire.
- Sky-immo s'installe sur des sites qui ont déjà leur plan comptable et d'autres applications. Le paiement ne doit rien y modifier sans l'accord d'un administrateur.

## Décision

Sky-immo permet de solder une facture de loyer de deux façons. Chacune est optionnelle, et un même bailleur peut utiliser les deux.

### Confirmation par le bailleur

- Elle s'active pour tout le site, par une case à cocher dans les paramètres de Sky-immo. Tant que la case n'est pas cochée, l'application ne montre rien.
- Sur une facture due de l'un de ses biens, le bailleur clique sur « Marquer comme payée ». Il peut préciser la date du paiement et une référence, par exemple le numéro d'un transfert MoMo.
- La facture est soldée pour tout le reste dû. Le paiement porte le mode « Payé directement au bailleur ».
- En mode B, pour les biens du client lui-même, c'est le gestionnaire qui confirme, comme il décide déjà des demandes de maintenance.
- Une confirmation faite par erreur est annulée par le gestionnaire dans l'interface d'administration.

### Paiement en ligne par local_payments

- Il s'active bailleur par bailleur, dans les paramètres, quand le bailleur dispose de son propre compte chez un agrégateur pris en charge par local_payments.
- L'argent arrive sur le compte du bailleur. Sky ne le détient à aucun moment et n'a rien à reverser.
- Le site ne garde que des accès qui servent à demander un paiement et à en vérifier l'issue. Un compte dont les accès permettraient aussi de retirer l'argent n'est pas accepté.
- local_payments vérifie le paiement auprès de l'agrégateur. La facture est ensuite soldée automatiquement, avec le mode « Paiement en ligne ».
- Un paiement règle une seule facture.

### Boutons de l'application

| Espace    | Bouton               | Affiché quand                                      | Effet                                                                                                         |
| --------- | -------------------- | --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Locataire | Payer                | La facture est due et son bailleur a une passerelle | Ouvre directement la page de paiement                                                                         |
| Bailleur  | Demander le paiement | La facture d'un de ses locataires est due           | Avec passerelle : e-mail au locataire avec le lien de paiement. Sans passerelle : e-mail de rappel, sans lien |
| Bailleur  | Marquer comme payée | La facture est due et la confirmation est activée  | Solde la facture, comme décrit plus haut                                                                     |

Une demande de paiement part au plus une fois par jour pour une même facture. Une facture soldée n'affiche plus aucun de ces boutons.

### Règles communes aux deux façons

- Le bailleur ne peut pas confirmer une facture tant qu'un paiement en ligne est en cours sur elle. Sans cette règle, le locataire risquerait de payer deux fois.
- Le locataire reçoit son reçu par e-mail, comme aujourd'hui. Le bailleur ne reçoit pas d'avis de paiement quand c'est lui qui a confirmé.
- Les deux façons enregistrent le paiement sur un même compte, « Loyers encaissés directement par les bailleurs », un par société. Ce compte est distinct de la caisse et de la banque de la société. Il garde la trace de l'argent reçu par les bailleurs sans le compter comme argent de la société.
- Ce compte et les deux modes de paiement sont créés par un administrateur, depuis les paramètres de Sky-immo. L'installation ne touche pas au plan comptable, et un compte ou un mode déjà présent sur le site n'est jamais modifié.
- Sky-immo fonctionne sans local_payments. Sur un tel site, seule la confirmation par le bailleur est possible.
- Les montants reçus par chaque bailleur se lisent dans l'application à partir des factures de ses biens. Il n'y a pas de compte par bailleur.

Dans le site, le compte et les modes portent des noms anglais, qui ne se traduisent pas : « Rent collected by landlord » pour le compte, « Payment outside the app » pour le mode « Payé directement au bailleur », et « Payment through a gateway » pour le mode « Paiement en ligne ».

Cette décision modifie le point 1 de l'ADR principale : en plus de la maintenance, l'application permet désormais de solder une facture.

## Fonctionnement

### Composants et liens

```mermaid
flowchart LR
    subgraph USERS["Utilisateurs"]
        LOC["Locataire"]
        BAI["Bailleur"]
        GES["Gestionnaire<br/>(interface d'administration)"]
    end

    subgraph SITE["Site Frappe"]
        APP["Sky-immo<br/>application"]
        PAR["Paramètres Sky-immo<br/>confirmation, passerelles,<br/>compte, modes de paiement"]
        PROPMS["PropMS<br/>baux et échéanciers"]
        ERP["ERPNext<br/>factures et paiements"]
        LP["local_payments<br/>page de paiement"]
        CPT["Compte : loyers encaissés<br/>directement par les bailleurs"]
    end

    AGR["Agrégateur<br/>compte du bailleur"]

    PROPMS -- "génère les factures" --> ERP
    GES -- "configure" --> PAR
    LOC -- "Payer" --> APP
    BAI -- "Demander le paiement<br/>Marquer comme payée" --> APP
    APP -- "lit" --> PAR
    APP -- "confirmation du bailleur" --> ERP
    APP -- "paiement en ligne" --> LP
    LP -- "demande et vérifie" --> AGR
    LP -- "paiement confirmé" --> ERP
    ERP -- "enregistre le paiement" --> CPT
    AGR -. "le bailleur retire son argent" .-> BAI
    ERP -. "reçu par e-mail" .-> LOC
```

### Mise en service sur un site

```mermaid
sequenceDiagram
    autonumber
    actor G as Gestionnaire
    participant P as Paramètres Sky-immo
    participant D as Site

    G->>P: Crée ou choisit le compte d'encaissement direct de la société
    P->>D: Crée le compte s'il n'existe pas, sans modifier les autres
    G->>P: Crée les modes « Payé directement au bailleur » et « Paiement en ligne »
    opt Confirmation par le bailleur
        G->>P: Coche la case d'activation
    end
    opt Paiement en ligne pour un bailleur
        Note over G,D: Le bailleur a ouvert son compte chez l'agrégateur
        G->>D: Enregistre la passerelle du bailleur dans local_payments
        G->>P: Associe cette passerelle au bailleur
    end
```

### Paiement en ligne par le locataire

```mermaid
sequenceDiagram
    autonumber
    actor L as Locataire
    participant A as Sky-immo
    participant P as Page de paiement (local_payments)
    participant G as Agrégateur
    participant D as Site (ERPNext)
    actor B as Bailleur

    L->>A: Ouvre une facture due et clique sur « Payer »
    A->>A: Vérifie que la facture est la sienne, due, et que le bailleur a une passerelle
    A->>P: Prépare le paiement avec la passerelle du bailleur
    A-->>L: Ouvre la page de paiement
    L->>P: Saisit son numéro MoMo ou Orange Money
    P->>G: Envoie la demande de paiement
    G-->>L: Demande de validation sur le téléphone
    L->>G: Valide avec son code secret
    P->>G: Vérifie l'issue du paiement
    alt Paiement réussi
        G-->>P: Payé
        P->>D: Paiement confirmé
        D->>D: Facture soldée, mode « Paiement en ligne »
        D-->>L: Reçu par e-mail
        D-->>B: Avis de paiement par e-mail
        Note over G,B: L'argent est sur le compte du bailleur chez l'agrégateur
    else Refusé ou expiré
        G-->>P: Échec
        P-->>L: Propose de réessayer. La facture reste due
    end
```

### Demande de paiement par le bailleur

```mermaid
sequenceDiagram
    autonumber
    actor B as Bailleur
    participant A as Sky-immo
    actor L as Locataire

    B->>A: Clique sur « Demander le paiement » sur une facture due
    A->>A: Vérifie que la facture concerne un de ses biens, est due, et n'a pas eu de demande dans la journée
    alt Le bailleur a une passerelle
        A-->>L: E-mail avec le lien de paiement
        Note over L: Le locataire paie comme dans le paiement en ligne
    else Pas de passerelle
        A-->>L: E-mail de rappel, sans lien
        Note over L,B: Le locataire paie hors de l'application, puis le bailleur confirme
    end
    A-->>B: Demande envoyée
```

### Confirmation par le bailleur

```mermaid
sequenceDiagram
    autonumber
    actor L as Locataire
    actor B as Bailleur
    participant A as Sky-immo
    participant D as Site (ERPNext)

    L->>B: Paie en main propre ou par transfert
    B->>A: Clique sur « Marquer comme payée », avec la date et une référence
    A->>A: Vérifie que la confirmation est activée et que la facture concerne un de ses biens et est due
    alt Un paiement en ligne est en cours sur cette facture
        A-->>B: Refus : un paiement en ligne est en cours, réessayer plus tard
    else Aucun paiement en cours
        A->>D: Enregistre le paiement du reste dû, mode « Payé directement au bailleur »
        D->>D: Facture soldée
        D-->>L: Reçu par e-mail
        A-->>B: La facture apparaît payée
    end
    Note over B,D: En cas d'erreur, le gestionnaire annule le paiement dans l'interface d'administration
```

## Conséquences

### Positives

- Le locataire paie depuis l'application, et le bailleur signale lui-même un loyer reçu. Les factures, les reçus et le tableau de bord du bailleur se mettent à jour sans intervention du gestionnaire.
- Sky ne détient jamais l'argent des loyers. Il n'a ni reversement à faire ni fonds de tiers à gérer.
- Chaque paiement indique comment il a été réglé : confirmé par le bailleur, payé en ligne, ou enregistré par le gestionnaire.
- Un bailleur sans compte chez un agrégateur profite quand même de l'application, grâce à la confirmation et au rappel.
- Le plan comptable et les applications déjà présents sur un site restent tels quels. Rien n'est créé sans un administrateur.

### Négatives

- Le paiement en ligne n'est ouvert qu'aux bailleurs qui obtiennent un compte chez un agrégateur, ce que les exigences d'identification rendent difficile pour un particulier.
- Le site conserve les accès d'encaissement de chaque bailleur. Une intrusion permettrait de lancer des demandes de paiement sur ces comptes, mais pas d'en retirer l'argent.
- Les frais de l'agrégateur sont à la charge du bailleur, qui dépend aussi de ses délais de retrait.
- La confirmation repose sur la parole du bailleur. Une erreur se corrige dans l'interface d'administration.
- Le solde du compte d'encaissement direct ne fait qu'augmenter. Il cumule les loyers reçus par les bailleurs et ne représente aucun argent disponible pour la société.

## Mise en œuvre

Quatre tickets, à réaliser dans l'ordre. Chacun se termine par ses tests, et il n'est terminé que lorsqu'ils passent. Commencer sur un site de test. Le dernier ticket n'a de sens qu'une fois qu'un premier bailleur a un compte chez un agrégateur.

| Ordre | Ticket                              | Contenu                                                                                                                                                                             | Tests en fin de ticket                                                                                                                                                     | Statut    |
| ----- | ----------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------- |
| 1     | Paramètres de paiement             | Compte d'encaissement direct par société, deux modes de paiement, case d'activation de la confirmation, passerelle par bailleur                                                   | Création sans toucher aux comptes existants, refus si le compte casse la sélection automatique, installation répétée sans effet, site sans local_payments             | À créer |
| 2     | Confirmation par le bailleur        | Bouton « Marquer comme payée », vérifications, enregistrement du paiement, reçu au locataire, mode « Payé directement au bailleur » affiché sur les factures et les reçus | Deux bailleurs sur un même site, bouton absent si la case est décochée, facture d'un autre bailleur refusée, double confirmation refusée                              | Fait (IMMO-08) |
| 3     | Demande de paiement par le bailleur | Bouton « Demander le paiement », e-mail avec lien ou simple rappel, une demande par jour et par facture                                                                           | Avec et sans passerelle, deuxième demande du jour refusée, e-mail reçu par les locataires du bien seulement                                                             | Fait (IMMO-09) |
| 4     | Paiement en ligne par le locataire  | Bouton « Payer », page de paiement, solde automatique de la facture, mode « Paiement en ligne » affiché, mise à jour de l'ADR principale et de la documentation d'usage       | Un bailleur avec les deux façons de se faire payer, confirmation refusée pendant un paiement en ligne, paiement confirmé puis facture soldée, site sans local_payments | Fait (IMMO-10) |
