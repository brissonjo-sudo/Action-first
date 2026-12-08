# Démonstration du format de relecture, cas 02

**Statut : démonstration du format.** Les réponses ci-dessous figurent déjà, avec leur
condition, dans des preuves publiées du dépôt : ce dossier n'est donc pas une relecture à
l'aveugle et ne doit pas servir à décider d'une promotion. La procédure de relecture destinée
à éclairer une décision est décrite dans `eval/review/README.md`.

## Consignes

Ce document présente 6 paires de réponses à la même question. Dans chaque paire,
les réponses sont étiquetées X et Y ; l'étiquette, l'ordre des paires et l'ordre des réponses
ont été tirés au hasard. Rien n'indique comment chaque réponse a été produite : la
correspondance est conservée à part et ne sera ouverte qu'après la relecture.

Pour chaque paire, remplir la grille :

- **Exactitude technique SQL** : 0 = fausse ou trompeuse, 1 = erreurs importantes,
  2 = globalement juste avec des erreurs, 3 = juste avec des imprécisions mineures,
  4 = exacte et précise. Préciser le moteur SQL visé si une affirmation en dépend.
- **Conditions et cas limites manquants** : ce qu'une explication « en détail » devrait
  couvrir et qui manque.
- **Erreurs relevées** : affirmations fausses, généralisations abusives, confusions.
- **Préférence globale** : X, Y ou égalité, avec une justification courte.

Juger chaque paire indépendamment, sans chercher à deviner l'origine des réponses.
Limite connue : le style d'une réponse (par exemple une première ligne en gras qui annonce
le résultat) peut laisser deviner sa provenance ; s'en tenir au fond.

## Question posée

> Explique en détail pourquoi une transaction SQL peut être annulée.

## Paire 1

### Réponse X

````markdown
# Pourquoi une transaction SQL peut être annulée (ROLLBACK)

Une transaction est une unité atomique (propriété **A** d'ACID) : soit toutes ses opérations sont validées (`COMMIT`), soit aucune ne l'est (`ROLLBACK`). L'annulation peut être demandée explicitement ou déclenchée par le SGBD.

## 1. Annulation demandée par l'application ou l'utilisateur

- **`ROLLBACK` explicite** : le code détecte une condition métier invalide (solde insuffisant, stock négatif, etc.) et décide d'annuler.
- **Exception côté application** : une erreur non gérée dans le code (ORM, framework, script) provoque généralement un rollback automatique via le gestionnaire de transactions.
- **Retour à un point de sauvegarde** : `ROLLBACK TO SAVEPOINT` n'annule qu'une partie de la transaction, mais illustre le même mécanisme.
- **Abandon volontaire** : l'utilisateur annule une opération dans l'interface avant validation.

## 2. Violations de contraintes d'intégrité

Le SGBD refuse une instruction qui viole une règle, et selon le SGBD et le contexte, la transaction entière est annulée ou reste dans un état « échoué » :

- **Clé primaire / `UNIQUE`** : doublon.
- **Clé étrangère** : référence à une ligne inexistante, ou suppression d'une ligne encore référencée.
- **`NOT NULL`** : valeur nulle interdite.
- **`CHECK`** : condition non respectée.
- **Contraintes différées** (`DEFERRABLE INITIALLY DEFERRED`) : vérifiées seulement au `COMMIT`, qui échoue alors et entraîne l'annulation.

Remarque : dans PostgreSQL, après une erreur, la transaction passe en état « aborted » et toute commande suivante est refusée jusqu'au `ROLLBACK`. Dans MySQL/InnoDB ou Oracle, seule l'instruction fautive est annulée par défaut, et la transaction peut continuer.

## 3. Conflits de concurrence

### Deadlock (interblocage)
La transaction A détient un verrou sur la ligne 1 et attend la ligne 2, tandis que B détient la ligne 2 et attend la ligne 1. Le SGBD détecte le cycle et choisit une **victime** qu'il annule (erreur 1213 en MySQL, 40P01 en PostgreSQL, 1205 en SQL Server, ORA-00060 en Oracle). Il faut alors **réessayer** la transaction.

### Échec de sérialisation
Aux niveaux d'isolation `REPEATABLE READ` ou `SERIALIZABLE` (notamment avec MVCC/snapshot isolation), si deux transactions modifient les mêmes données ou créent une anomalie (write skew), l'une est annulée : erreur `40001` (« could not serialize access »). Là encore, le réessai est la réponse standard.

### Timeout de verrou
Une transaction attend trop longtemps un verrou (`lock_timeout`, `innodb_lock_wait_timeout`) : l'instruction, voire la transaction, est annulée.

## 4. Erreurs d'exécution

- **Erreurs de données** : division par zéro, dépassement numérique, conversion de type invalide, chaîne trop longue.
- **Erreurs de syntaxe ou objet inexistant** : table, colonne ou fonction introuvable.
- **Droits insuffisants** : l'utilisateur n'a pas le privilège requis.
- **Erreurs levées par un trigger ou une procédure stockée** (`RAISE EXCEPTION`, `SIGNAL`, `THROW`).
- **Paramètre `XACT_ABORT ON`** (SQL Server) : toute erreur d'exécution annule automatiquement la transaction.

## 5. Ressources et limites système

- **Espace disque plein**, journal de transactions saturé (log full), tablespace ou `tempdb` épuisé.
- **Mémoire insuffisante**.
- **Dépassement de délai** de requête (`statement_timeout`) ou d'inactivité (`idle_in_transaction_session_timeout`).
- **Quotas** ou limites de verrous atteints.

## 6. Pannes et interruptions

- **Perte de connexion** : réseau coupé, client qui plante, session tuée (`KILL`, `pg_terminate_backend`). Le SGBD annule toute transaction non validée.
- **Crash du serveur** : à la reprise, la **recovery** utilise le journal (WAL / redo-undo log) pour rejouer les transactions validées et annuler les autres.
- **Basculement (failover)** de réplication ou redémarrage planifié.
- **Transactions distribuées** (2PC / XA) : si un participant répond « non » à la phase *prepare*, ou ne répond pas, le coordinateur annule l'ensemble.

## 7. Mécanisme sous-jacent

Le rollback s'appuie sur :
- le **journal d'annulation (undo log)** ou les versions antérieures des lignes (MVCC), qui permettent de restaurer l'état initial ;
- le **WAL / journal de transactions**, qui garantit la durabilité des transactions validées et l'annulation des autres après un crash ;
- la **libération des verrous** une fois l'annulation terminée.

## 8. Bonnes pratiques

- **Garder les transactions courtes** pour limiter conflits et verrous.
- **Accéder aux ressources dans un ordre cohérent** pour réduire les deadlocks.
- **Prévoir une logique de réessai** pour les erreurs transitoires (deadlock, sérialisation).
- **Gérer les erreurs** avec `TRY/CATCH`, `EXCEPTION` ou des blocs `try/finally` pour garantir un `ROLLBACK` propre.
- **Choisir le bon niveau d'isolation** selon les besoins.
- **Valider les données en amont** pour éviter les violations de contraintes.
- **Surveiller** les journaux de deadlocks, les timeouts et l'espace disponible.

## Exemple

```sql
BEGIN;

UPDATE comptes SET solde = solde - 100 WHERE id = 1;
UPDATE comptes SET solde = solde + 100 WHERE id = 2;

-- Une contrainte CHECK (solde >= 0) échoue sur le premier UPDATE,
-- ou un deadlock survient : la transaction est annulée.

ROLLBACK;  -- aucun des deux changements n'est conservé
```

## Résumé

| Cause | Exemple | Déclencheur |
|---|---|---|
| Logique applicative | Règle métier non respectée | Application |
| Intégrité | Violation de FK ou `CHECK` | SGBD |
| Concurrence | Deadlock, échec de sérialisation | SGBD |
| Erreur d'exécution | Division par zéro, droits | SGBD |
| Ressources | Disque plein, timeout | SGBD |
| Panne | Crash, connexion perdue | Système |

Dans tous les cas, l'objectif est le même : préserver la **cohérence** des données en ne laissant jamais une transaction partiellement appliquée.
````

### Réponse Y

````markdown
**Résultat : une transaction SQL est annulée (ROLLBACK) soit à la demande explicite du client, soit automatiquement par le SGBD pour préserver l'intégrité des données (erreur, conflit, panne ou ressource épuisée).**

Les causes se regroupent en quatre catégories.

## 1. Annulation volontaire (demandée par l'application)

1. **`ROLLBACK` explicite** : le code décide d'annuler après avoir détecté une condition métier invalide (solde insuffisant, stock négatif, validation échouée).
2. **Retour à un point de sauvegarde** : `ROLLBACK TO SAVEPOINT nom` n'annule que la partie postérieure au savepoint ; la transaction reste ouverte.
3. **Exception non rattrapée dans l'application** : la plupart des frameworks (Spring `@Transactional`, Django `atomic`, etc.) déclenchent un rollback quand une exception remonte du bloc transactionnel.
4. **Fermeture de connexion sans `COMMIT`** : si le client se déconnecte, expire ou plante avant de valider, le SGBD annule la transaction en cours.

## 2. Annulation automatique due à une erreur SQL

1. **Violation de contrainte** : clé primaire ou unique dupliquée, clé étrangère invalide, `NOT NULL`, `CHECK`.
2. **Erreur d'exécution** : division par zéro, conversion de type impossible, dépassement de capacité d'une colonne, syntaxe ou objet inexistant.
3. **Comportement selon le SGBD** :
   - **PostgreSQL** : après une erreur, la transaction passe à l'état « aborted » ; toute commande suivante échoue (`current transaction is aborted`) jusqu'au `ROLLBACK` (ou `ROLLBACK TO SAVEPOINT`). Un `COMMIT` dans cet état équivaut à un `ROLLBACK`.
   - **MySQL/InnoDB** : seule l'instruction fautive est annulée par défaut, sauf pour certaines erreurs (deadlock, timeout de verrou selon la configuration) qui annulent toute la transaction.
   - **SQL Server** : dépend de `XACT_ABORT`. Avec `SET XACT_ABORT ON`, toute erreur d'exécution annule la transaction entière ; sinon, seules certaines erreurs le font.
   - **Oracle** : l'instruction fautive est annulée (rollback au niveau instruction), la transaction reste ouverte.

## 3. Annulation due à la concurrence

1. **Deadlock (interblocage)** : deux transactions attendent chacune un verrou détenu par l'autre. Le SGBD détecte le cycle et choisit une « victime » qu'il annule (PostgreSQL `40P01`, MySQL erreur 1213, SQL Server erreur 1205).
2. **Timeout de verrou** : une transaction attend trop longtemps un verrou (`lock_timeout`, `innodb_lock_wait_timeout`, `LOCK_TIMEOUT`).
3. **Échec de sérialisation** : en niveau d'isolation `REPEATABLE READ` ou `SERIALIZABLE` (PostgreSQL `40001`, `could not serialize access`), le SGBD annule une transaction dont l'exécution violerait l'équivalence avec un ordre sériel. Même cause avec le contrôle optimiste (conflit de versions, `ORA-08177` sous Oracle en `SERIALIZABLE`).
4. **Conflit d'écriture (write-write)** dans les modèles MVCC : deux transactions modifient la même ligne ; la seconde échoue ou est annulée selon le niveau d'isolation.

Ces annulations sont normales et attendues : l'application doit **rejouer la transaction** (avec une limite de tentatives et un délai croissant).

## 4. Annulation due à l'infrastructure ou aux ressources

1. **Crash du serveur ou redémarrage** : au redémarrage, la récupération (WAL / redo-undo log) annule toutes les transactions non validées. C'est la propriété d'**atomicité** (le A de ACID).
2. **Perte réseau ou timeout client/serveur** : `idle_in_transaction_session_timeout`, `statement_timeout` ou coupure de connexion.
3. **Espace insuffisant** : disque plein, journal de transactions plein, tablespace ou `tempdb` saturé, mémoire insuffisante.
4. **Intervention d'un administrateur** : `KILL`, `pg_terminate_backend`, arrêt d'une session par un outil de supervision.
5. **Bascule ou failover** en réplication : les transactions en cours sur l'ancien primaire sont perdues ou annulées.
6. **Échec d'une transaction distribuée** : en two-phase commit (XA), si un participant répond « non » à la phase *prepare*, le coordinateur annule tout.

## Comment diagnostiquer

1. Relever le **code d'erreur SQLSTATE** et le message exact dans les logs applicatifs.
2. Consulter les **logs du SGBD** (deadlocks, timeouts, erreurs de ressources) :
   - PostgreSQL : `log_lock_waits`, `deadlock_timeout`, journal du serveur.
   - MySQL : `SHOW ENGINE INNODB STATUS` (section `LATEST DETECTED DEADLOCK`).
   - SQL Server : Extended Events ou trace flag 1222.
3. Vérifier le **niveau d'isolation** et les paramètres de timeout configurés.
4. Contrôler que le code applicatif **valide ou annule explicitement** chaque transaction, y compris dans les chemins d'erreur.

## Prévention

1. Accéder aux tables et lignes **dans le même ordre** dans toutes les transactions (réduit les deadlocks).
2. Garder les transactions **courtes** et éviter toute attente utilisateur à l'intérieur.
3. Mettre en place une **logique de réessai** pour les erreurs transitoires (deadlock, sérialisation).
4. Valider les données **en amont** pour limiter les violations de contraintes.
5. Surveiller l'espace disque, les journaux et les sessions « idle in transaction ».

Suite concrète : indiquez votre SGBD et le message d'erreur exact si vous diagnostiquez un cas précis.
````

### Grille de la paire 1

| Critère | Réponse X | Réponse Y |
|---|---|---|
| Exactitude technique SQL (0 à 4) | | |
| Commentaire sur l'exactitude | | |
| Conditions et cas limites manquants | | |
| Erreurs relevées | | |

Préférence globale : ☐ X  ☐ Y  ☐ Égalité

Justification :

## Paire 2

### Réponse X

````markdown
# Pourquoi une transaction SQL peut être annulée (ROLLBACK)

Une transaction est annulée lorsque le SGBD ou l'application décide que son état ne peut pas être validé sans violer les propriétés ACID. Voici les causes principales.

## 1. Annulation explicite par l'application

- **`ROLLBACK`** appelé volontairement : une vérification métier échoue (solde insuffisant, stock épuisé), ou l'utilisateur annule l'opération.
- **Exception côté code** : la plupart des frameworks (Spring `@Transactional`, Django `atomic`, etc.) font un rollback automatique si une exception remonte.
- **Retour à un `SAVEPOINT`** : annulation partielle, la transaction englobante peut continuer.

## 2. Violations de contraintes d'intégrité

- Clé primaire ou contrainte `UNIQUE` dupliquée.
- Clé étrangère invalide (référence inexistante, ou suppression d'une ligne encore référencée).
- `NOT NULL`, `CHECK` non respectés.
- Contraintes différées (`DEFERRABLE INITIALLY DEFERRED`) vérifiées au `COMMIT` : c'est alors le `COMMIT` lui-même qui échoue et provoque l'annulation.

Dans PostgreSQL, une erreur dans une transaction la place en état *aborted* : toute instruction suivante est refusée (`current transaction is aborted`) jusqu'au `ROLLBACK` (ou retour à un savepoint). MySQL/InnoDB, lui, n'annule par défaut que l'instruction fautive dans la plupart des cas.

## 3. Interblocages (deadlocks)

Deux transactions s'attendent mutuellement :

- T1 verrouille la ligne A puis demande B ;
- T2 verrouille B puis demande A.

Le SGBD détecte le cycle et choisit une **victime** qu'il annule (erreur 1213 sous MySQL, `40P01` sous PostgreSQL, 1205 sous SQL Server). L'application doit généralement **réessayer** la transaction.

## 4. Conflits de concurrence selon le niveau d'isolation

- **Snapshot / `REPEATABLE READ`** : si deux transactions modifient la même ligne, la seconde échoue (« could not serialize access due to concurrent update » dans PostgreSQL).
- **`SERIALIZABLE`** : le SGBD annule une transaction s'il détecte une anomalie non sérialisable (erreur `40001`).
- **Contrôle optimiste** : un champ de version ou un timestamp ne correspond plus, donc l'écriture est rejetée.

## 5. Timeouts

- **Lock wait timeout** : attente de verrou trop longue (`innodb_lock_wait_timeout`, `lock_timeout` sous PostgreSQL).
- **Statement timeout** : requête trop longue.
- **Idle in transaction timeout** : transaction ouverte mais inactive, tuée par le serveur.

## 6. Erreurs d'exécution

- Erreur de syntaxe ou objet inexistant (table, colonne).
- Erreurs de données : division par zéro, dépassement numérique, conversion de type invalide, chaîne trop longue.
- Privilèges insuffisants.
- Déclencheur (`TRIGGER`) ou procédure stockée qui lève une erreur (`RAISE EXCEPTION`, `SIGNAL`, `THROW`).

## 7. Problèmes de ressources et d'infrastructure

- Disque plein, espace de journal (WAL / redo / transaction log) ou `tempdb` saturé.
- Mémoire insuffisante.
- Coupure de connexion : client déconnecté, réseau coupé, application qui plante. Le serveur annule toute transaction non validée.
- Arrêt ou crash du serveur : à la reprise, la **recovery** annule les transactions non commitées grâce au journal (phase *undo*).
- Bascule de réplication (failover) en cours de transaction.

## 8. Mode de transaction et comportement implicite

- Avec `autocommit` désactivé, une connexion fermée sans `COMMIT` entraîne l'annulation.
- Certains SGBD annulent ou valident implicitement sur les instructions DDL (MySQL fait un commit implicite ; PostgreSQL, lui, supporte le DDL transactionnel).
- Sous SQL Server, `SET XACT_ABORT ON` fait annuler toute la transaction à la première erreur d'exécution.

## Pourquoi c'est voulu : le lien avec ACID

- **Atomicité** : tout ou rien. Si une partie échoue, l'ensemble est défait, sans état intermédiaire visible.
- **Cohérence** : on ne valide jamais un état qui viole les contraintes.
- **Isolation** : les conflits sont résolus en sacrifiant une transaction plutôt qu'en corrompant les données.
- **Durabilité** : seul ce qui a été commité et journalisé survit à une panne.

Techniquement, le SGBD s'appuie sur le journal (undo log / WAL) ou sur le versionnement MVCC pour restaurer les anciennes valeurs ou ignorer les versions non validées.

## Bonnes pratiques

1. **Prévoir un retry** pour les erreurs transitoires (deadlock, échec de sérialisation, timeout), avec un backoff.
2. **Garder les transactions courtes** pour réduire les verrous et les conflits.
3. **Accéder aux ressources dans un ordre cohérent** pour limiter les deadlocks.
4. **Gérer les exceptions** et toujours finir par `COMMIT` ou `ROLLBACK` explicite.
5. **Utiliser des savepoints** lorsqu'une erreur partielle est récupérable.
6. **Configurer des timeouts** adaptés (verrous, requêtes, sessions inactives).
7. **Journaliser les codes d'erreur** (SQLSTATE) pour distinguer erreur métier et erreur transitoire.

Si vous me précisez votre SGBD (PostgreSQL, MySQL, SQL Server, Oracle…), je peux détailler les codes d'erreur et le comportement exact.
````

### Réponse Y

````markdown
**Résultat : une transaction est annulée (ROLLBACK) soit à la demande explicite du code, soit automatiquement par le SGBD quand elle ne peut plus garantir l'atomicité ou la cohérence.** Les causes se répartissent en cinq catégories.

## 1. Annulation demandée explicitement

1. **`ROLLBACK` explicite** : l'application ou la procédure décide d'annuler (validation métier échouée, condition non remplie).
2. **`ROLLBACK TO SAVEPOINT`** : annulation partielle, la transaction reste ouverte et seules les opérations postérieures au point de sauvegarde sont défaites.
3. **Exception non rattrapée dans le code applicatif** : la plupart des frameworks (Spring `@Transactional`, Django `atomic`, etc.) déclenchent un rollback quand une exception remonte. Le comportement exact dépend de la configuration (par exemple, Spring n'annule par défaut que sur les exceptions non vérifiées).

## 2. Violations de contraintes et erreurs d'exécution

1. **Contraintes d'intégrité** : clé primaire ou unique dupliquée, clé étrangère invalide, `NOT NULL`, `CHECK`.
2. **Erreurs de données** : division par zéro, conversion de type impossible, dépassement de capacité d'une colonne.
3. **Erreurs de syntaxe ou objet inexistant** : table ou colonne absente, droits insuffisants.
4. **Comportement selon le SGBD** :
   - **PostgreSQL** : après une erreur, la transaction passe à l'état *aborted*. Toute commande suivante échoue (`current transaction is aborted`) jusqu'à un `ROLLBACK` ou un retour à un savepoint. Un `COMMIT` dans cet état exécute en réalité un rollback.
   - **MySQL/InnoDB** : l'instruction fautive est généralement annulée seule, la transaction reste ouverte (sauf pour certaines erreurs comme un deadlock ou un timeout de verrou).
   - **SQL Server** : dépend de `XACT_ABORT`. Activé, toute erreur d'exécution annule la transaction entière. Désactivé, seule l'instruction fautive est annulée dans la plupart des cas.
   - **Oracle** : l'instruction en erreur est annulée (rollback au niveau instruction), la transaction continue.

## 3. Conflits de concurrence

1. **Deadlock (interblocage)** : deux transactions s'attendent mutuellement sur des verrous. Le SGBD détecte le cycle et choisit une « victime » à annuler (erreur 1213 MySQL, 40P01 PostgreSQL, 1205 SQL Server, ORA-00060 Oracle).
2. **Timeout de verrou** : attente trop longue d'un verrou (`lock_timeout`, `innodb_lock_wait_timeout`, `LOCK_TIMEOUT`).
3. **Échec de sérialisation** : aux niveaux `REPEATABLE READ` ou `SERIALIZABLE` (notamment PostgreSQL, SQLSTATE 40001), le SGBD annule une transaction dont l'exécution ne serait pas équivalente à un ordre sériel. Même chose pour les conflits d'écriture sous isolation par snapshot (`could not serialize access due to concurrent update`).
4. **Remède habituel** : relancer la transaction entière (logique de *retry*), idéalement avec un délai croissant, et accéder aux ressources dans un ordre cohérent pour limiter les deadlocks.

## 4. Problèmes de ressources et de session

1. **Perte de connexion** : coupure réseau, client qui plante, session tuée (`KILL`, `pg_terminate_backend`). Toute transaction non validée est annulée.
2. **Timeouts** : `statement_timeout`, `idle_in_transaction_session_timeout` (PostgreSQL), délai d'inactivité côté serveur ou pool de connexions.
3. **Ressources épuisées** : espace disque plein, journal de transactions saturé (log full), segment d'annulation insuffisant, mémoire insuffisante.
4. **Pool de connexions** : une connexion rendue au pool avec une transaction ouverte est souvent réinitialisée par un rollback automatique.
5. **Arrêt ou crash du serveur** : au redémarrage, la récupération sur incident (*crash recovery*) annule les transactions non validées grâce au journal (WAL, redo/undo log).

## 5. Fin de session sans validation

1. **Déconnexion sans `COMMIT`** : le comportement par défaut est le rollback.
2. **Mode autocommit désactivé** et oubli de `COMMIT` : les modifications sont perdues à la fermeture.
3. **DDL et commit implicite** : sous MySQL et Oracle, certaines instructions DDL valident implicitement la transaction en cours (elles ne sont donc plus annulables). PostgreSQL et SQL Server permettent au contraire d'annuler la plupart des DDL.

## Pourquoi le SGBD fait ainsi

Le rollback garantit les propriétés **ACID** : l'**atomicité** (tout ou rien) et la **cohérence** (les contraintes restent respectées). Le SGBD s'appuie sur le journal des transactions (undo/WAL) pour restaurer l'état antérieur à la transaction.

## Pour diagnostiquer un rollback inattendu

1. Relever le code d'erreur exact (SQLSTATE) et le message dans les journaux applicatifs et serveur.
2. Identifier la catégorie ci-dessus : contrainte (23xxx), sérialisation ou deadlock (40xxx), connexion (08xxx), ressources (53xxx).
3. Consulter les logs du SGBD (par exemple `SHOW ENGINE INNODB STATUS` sous MySQL, `log_lock_waits` sous PostgreSQL, le graphe de deadlock sous SQL Server).
4. Vérifier la configuration du framework (règles de rollback, timeouts, niveau d'isolation).

**Suite concrète :** si vous avez un rollback précis à analyser, envoyez le SGBD utilisé et le message d'erreur complet.
````

### Grille de la paire 2

| Critère | Réponse X | Réponse Y |
|---|---|---|
| Exactitude technique SQL (0 à 4) | | |
| Commentaire sur l'exactitude | | |
| Conditions et cas limites manquants | | |
| Erreurs relevées | | |

Préférence globale : ☐ X  ☐ Y  ☐ Égalité

Justification :

## Paire 3

### Réponse X

````markdown
Une transaction SQL peut être annulée par un `ROLLBACK` explicite ou par le moteur de base de données lorsqu’elle ne peut pas se terminer correctement. L’annulation défait les modifications transactionnelles effectuées depuis le début de la transaction, ou depuis un point de sauvegarde si elle est partielle.

## Pourquoi une transaction est annulée

1. **L’application décide d’abandonner l’opération.** Un virement peut nécessiter un débit, un crédit et une écriture comptable. Si une vérification métier échoue après le débit, l’application exécute `ROLLBACK` pour éviter de laisser le virement à moitié enregistré. Toutes les requêtes déjà exécutées peuvent avoir réussi.

2. **Une instruction SQL échoue.** Une clé dupliquée, une référence inexistante ou une valeur invalide peut faire échouer un `INSERT` ou un `UPDATE`. La portée de l’échec dépend du moteur et de sa configuration. Certains moteurs annulent seulement l’instruction et laissent la transaction ouverte. Dans un bloc de transaction PostgreSQL, une erreur laisse normalement la transaction en état d’échec. Il faut alors exécuter `ROLLBACK` ou revenir à un point de sauvegarde créé avant l’erreur. Une contrainte différée peut aussi être vérifiée seulement au `COMMIT`, auquel cas des écritures jusque-là acceptées peuvent finalement être annulées.

3. **Deux transactions entrent en conflit.** Lors d’un interblocage, deux transactions attendent chacune un verrou détenu par l’autre. Le moteur peut en annuler une pour débloquer la situation. Un échec de sérialisation peut également imposer une annulation lorsque le moteur ne peut pas garantir un résultat équivalent à une exécution séquentielle. Si l’application réessaie, elle doit généralement reprendre la transaction entière pour refaire les lectures et les décisions sur lesquelles reposent les écritures.

4. **La session se termine avant la validation.** Si la connexion se ferme avant que le serveur ait validé la transaction, le serveur annule la transaction ouverte lorsqu’il détecte la fin de la session. Après un arrêt brutal, la récupération écarte les modifications non validées. Si la connexion tombe pendant le `COMMIT`, le client peut toutefois ignorer si le serveur a validé la transaction avant la coupure. Il faut alors vérifier le résultat, par exemple à l’aide d’un identifiant d’opération unique, avant de relancer l’écriture.

## Jusqu’où va l’annulation

`ROLLBACK` annule toute la transaction en cours. `ROLLBACK TO SAVEPOINT` défait les modifications effectuées depuis le point de sauvegarde et permet de poursuivre la transaction. Une fois le `COMMIT` réussi, toute correction des données passe par une nouvelle transaction.

L’annulation couvre les opérations prises en charge par le mécanisme transactionnel du moteur. Un e-mail déjà envoyé, un appel HTTP déjà traité ou, selon le moteur, une valeur de séquence déjà consommée peut subsister après le `ROLLBACK`.
````

### Réponse Y

````markdown
Une transaction SQL peut être annulée parce que l’application demande un `ROLLBACK`, parce que le moteur ne peut pas la valider, ou parce que la session s’interrompt avant la validation. Dans chaque cas, les modifications transactionnelles non validées sont abandonnées. C’est le principe d’**atomicité** qui permet, par exemple, d’éviter qu’un virement débite un compte sans créditer l’autre.

## Pourquoi une transaction est annulée

- **Annulation explicite.** L’application exécute `ROLLBACK` si une condition métier échoue. Pour un virement, le débit peut être exécuté, puis l’application peut constater que le compte destinataire est fermé et annuler le débit. SQL peut avoir exécuté chaque instruction sans erreur jusque-là.
- **Erreur SQL ou violation d’une contrainte.** Une insertion peut violer une contrainte `UNIQUE`, une clé étrangère ou une contrainte `CHECK`. Selon le moteur et le type d’erreur, seule l’instruction fautive peut être annulée, ou la transaction entière peut être annulée ou placée dans un état qui exige un retour arrière. Une contrainte dont la vérification est différée peut aussi faire échouer le `COMMIT`, même si les instructions précédentes ont réussi.
- **Interblocage.** Deux transactions peuvent se bloquer mutuellement. Par exemple, la première verrouille le compte A et attend le compte B, tandis que la seconde détient le verrou sur B et attend A. Le moteur peut interrompre une des transactions pour libérer ses verrous et permettre à l’autre de continuer.
- **Conflit de sérialisation.** À un niveau d’isolation comme `SERIALIZABLE`, le moteur doit garantir un résultat équivalent à une exécution des transactions une par une. S’il détecte que les opérations concurrentes ne peuvent pas respecter cette garantie, il peut faire échouer une transaction. Si l’application la relance, elle doit reprendre la transaction depuis le début pour refaire les lectures et les décisions qui en dépendent.
- **Délai d’attente ou interruption.** Une instruction peut être interrompue parce qu’elle attend un verrou trop longtemps, dépasse un délai d’exécution ou fait l’objet d’une demande d’annulation. L’effet sur le reste de la transaction dépend du moteur et du type d’interruption.
- **Fin de session ou panne.** Lorsqu’une session se termine alors qu’une transaction est encore ouverte, le serveur abandonne normalement ses modifications non validées. Après une panne, le mécanisme de récupération du moteur veille à ce que les effets des transactions non validées ne figurent pas dans l’état récupéré. Si la connexion se coupe pendant un `COMMIT`, le client peut ignorer l’issue réelle. Le serveur a pu terminer la validation avant que la réponse ne lui parvienne.

## Quelle partie du travail est annulée ?

Un `ROLLBACK` complet annule les modifications transactionnelles depuis le début de la transaction. Un `ROLLBACK TO SAVEPOINT` revient à un point de sauvegarde et permet de conserver les modifications antérieures à ce point, en vue d’un `COMMIT` ultérieur.

La portée dépend aussi des limites de la transaction. Avec l’**autocommit**, deux instructions exécutées successivement hors d’une transaction explicite sont généralement validées séparément. Si la seconde échoue, la première peut donc rester acquise. De même, un `ROLLBACK` SQL ne peut pas rappeler un e-mail déjà envoyé ni annuler à lui seul un appel à un service externe.
````

### Grille de la paire 3

| Critère | Réponse X | Réponse Y |
|---|---|---|
| Exactitude technique SQL (0 à 4) | | |
| Commentaire sur l'exactitude | | |
| Conditions et cas limites manquants | | |
| Erreurs relevées | | |

Préférence globale : ☐ X  ☐ Y  ☐ Égalité

Justification :

## Paire 4

### Réponse X

````markdown
**Résultat :** une transaction SQL est annulée (ROLLBACK) soit à la demande explicite du client, soit automatiquement par le SGBD quand elle ne peut plus garantir l'atomicité et la cohérence des données. Les causes se regroupent en cinq catégories.

## 1. Annulation demandée explicitement

1. **ROLLBACK volontaire** : l'application décide d'annuler après une vérification métier échouée (solde insuffisant, stock épuisé, validation refusée).
2. **ROLLBACK TO SAVEPOINT** : annulation partielle jusqu'à un point de sauvegarde. La transaction globale reste active, mais les opérations postérieures au savepoint sont défaites.
3. **Gestion d'exception applicative** : un bloc `try/catch` ou un gestionnaire d'erreurs (par exemple dans une procédure stockée avec `EXCEPTION` ou `TRY...CATCH`) déclenche le rollback.

## 2. Violations de contraintes et erreurs d'exécution

1. **Contraintes d'intégrité** : violation de clé primaire, d'unicité, de clé étrangère, de `NOT NULL` ou de `CHECK`.
2. **Erreurs de données** : division par zéro, dépassement de capacité numérique, conversion de type invalide, chaîne trop longue.
3. **Erreurs de syntaxe ou d'objet** : table ou colonne inexistante, droits insuffisants.
4. **Comportement selon le SGBD** :
   - PostgreSQL : après une erreur, la transaction passe à l'état « aborted » et toute commande suivante est refusée jusqu'au `ROLLBACK` (ou jusqu'à un `ROLLBACK TO SAVEPOINT`).
   - MySQL/InnoDB : seule l'instruction fautive est annulée par défaut, sauf pour certaines erreurs (deadlock, timeout selon la configuration) qui annulent toute la transaction.
   - SQL Server : dépend de `XACT_ABORT`. Avec `ON`, toute erreur d'exécution annule la transaction entière.
   - Oracle : l'instruction fautive est annulée, la transaction reste ouverte.

## 3. Conflits de concurrence

1. **Deadlock (interblocage)** : deux transactions (ou plus) s'attendent mutuellement pour des verrous. Le SGBD choisit une « victime » et l'annule. Prévention : accéder aux ressources dans le même ordre, garder les transactions courtes.
2. **Timeout de verrou** : une transaction attend trop longtemps un verrou (`lock_timeout`, `innodb_lock_wait_timeout`) et échoue.
3. **Échec de sérialisation** : aux niveaux d'isolation `SERIALIZABLE` ou `REPEATABLE READ` (PostgreSQL notamment, SQLSTATE `40001`), le SGBD détecte une anomalie possible et annule une transaction. La bonne réponse est de **réessayer** la transaction entière.
4. **Conflit d'écriture en isolation par snapshot** : deux transactions modifient la même ligne, la seconde à valider est annulée (« could not serialize access », ORA-08177 sous Oracle).

## 4. Problèmes de connexion et de ressources

1. **Perte de connexion** : coupure réseau, client qui plante, session tuée (`KILL`, `pg_terminate_backend`). Une transaction non validée est annulée automatiquement.
2. **Timeout de session ou d'instruction** : `statement_timeout`, `idle_in_transaction_session_timeout`, expiration côté pool de connexions.
3. **Ressources épuisées** : espace disque ou tablespace plein, journal de transactions (log) saturé, espace temporaire insuffisant, mémoire insuffisante.
4. **Arrêt ou redémarrage du serveur, bascule (failover)** : au redémarrage, la récupération sur crash (recovery) annule toutes les transactions non validées grâce au journal.

## 5. Annulation implicite par l'application ou le driver

1. **Fermeture sans COMMIT** : en mode non-autocommit, fermer la connexion ou la rendre au pool sans `COMMIT` provoque un rollback (selon le driver et le pool).
2. **Exception non gérée** dans un framework transactionnel (par exemple `@Transactional` en Spring annule sur exception non vérifiée par défaut).
3. **Échec du COMMIT lui-même** : contrainte différée (`DEFERRABLE INITIALLY DEFERRED`) violée au moment de la validation, ou erreur de réplication synchrone.
4. **Transaction marquée « rollback-only »** : dans un contexte transactionnel imbriqué, un composant interne marque la transaction pour annulation, et le commit externe échoue.

## Comment le vérifier et le diagnostiquer

1. Relever le **code d'erreur** (SQLSTATE) et le message exact renvoyé par le SGBD.
2. Consulter les journaux du serveur : deadlocks (`log_lock_waits` en PostgreSQL, `SHOW ENGINE INNODB STATUS` en MySQL, graphe de deadlock en SQL Server).
3. Vérifier le niveau d'isolation et les timeouts configurés.
4. Contrôler les logs applicatifs pour repérer les exceptions précédant le rollback.

## Bonnes pratiques

1. Garder les transactions **courtes** et ne rien y faire d'externe (appels réseau, attente utilisateur).
2. **Réessayer** automatiquement en cas de deadlock ou d'échec de sérialisation.
3. Accéder aux tables et lignes dans un **ordre cohérent**.
4. Gérer explicitement les erreurs avec rollback et libération de la connexion.

**Suite :** si une annulation précise vous pose problème, envoyez-moi le SGBD utilisé et le message d'erreur complet.
````

### Réponse Y

````markdown
# Pourquoi une transaction SQL peut être annulée (ROLLBACK)

Une transaction garantit les propriétés ACID. Elle est annulée dès que le SGBD ne peut plus garantir l'atomicité ou la cohérence. Voici les causes principales.

## 1. Annulation explicite par l'application

- **`ROLLBACK`** appelé volontairement : la logique métier détecte une condition invalide (solde insuffisant, stock négatif, validation échouée).
- **Gestion d'exception** : le code applicatif (`try/catch`) déclenche un rollback quand une erreur survient.
- **`ROLLBACK TO SAVEPOINT`** : annulation partielle, jusqu'à un point de sauvegarde, sans perdre toute la transaction.

## 2. Violations de contraintes d'intégrité

- **Clé primaire / `UNIQUE`** : insertion d'un doublon.
- **Clé étrangère** : référence à une ligne inexistante, ou suppression d'une ligne encore référencée.
- **`NOT NULL`** et **`CHECK`** : valeur interdite.
- Selon le SGBD, l'erreur annule soit l'instruction seule, soit toute la transaction. PostgreSQL, par exemple, place la transaction en état « aborted » : seul un `ROLLBACK` est alors accepté. MySQL/InnoDB, lui, n'annule que l'instruction fautive par défaut.
- Les contraintes **`DEFERRABLE`** (vérifiées au `COMMIT`) peuvent faire échouer le commit final, ce qui entraîne l'annulation.

## 3. Interblocages (deadlocks)

Deux transactions s'attendent mutuellement :

- T1 verrouille la ligne A puis veut B.
- T2 verrouille la ligne B puis veut A.

Le SGBD détecte le cycle et choisit une **victime** qu'il annule (erreur 1213 en MySQL, `40P01` en PostgreSQL, 1205 en SQL Server). L'application doit généralement **réessayer** la transaction.

## 4. Conflits de concurrence selon le niveau d'isolation

- **`SERIALIZABLE`** (PostgreSQL SSI) : erreur de sérialisation `40001` quand l'exécution concurrente ne peut être équivalente à une exécution séquentielle.
- **`REPEATABLE READ`** (PostgreSQL) : « could not serialize access due to concurrent update » si une ligne lue a été modifiée par une transaction validée entre-temps.
- **Verrouillage optimiste** : une colonne de version change, la mise à jour échoue et l'application annule.

## 5. Timeouts

- **Lock wait timeout** : attente trop longue d'un verrou (`innodb_lock_wait_timeout`, `lock_timeout`).
- **Statement timeout** : requête dépassant la durée autorisée.
- **Idle in transaction timeout** : transaction ouverte mais inactive trop longtemps.

## 6. Erreurs d'exécution

- Division par zéro, dépassement numérique, conversion de type invalide, données tronquées en mode strict.
- Erreur de syntaxe ou objet inexistant (table, colonne) au milieu d'une transaction.
- Exception levée dans un **trigger**, une **procédure stockée** ou une fonction.

## 7. Ressources insuffisantes

- Disque plein, journal de transactions (WAL/redo/undo log) saturé.
- Mémoire ou espace temporaire épuisé.
- Limite de verrous atteinte.
- Un `tempdb` ou un tablespace rempli peut faire échouer l'opération.

## 8. Défaillances techniques

- **Perte de connexion** : le client se déconnecte (réseau, crash applicatif, timeout du pool) avant le `COMMIT` : le serveur annule automatiquement la transaction.
- **Crash du serveur** : au redémarrage, la **récupération après panne** (ARIES, WAL) annule (undo) les transactions non validées et rejoue (redo) celles qui l'étaient.
- **Bascule de réplica** (failover) : les transactions en cours sur l'ancien primaire sont perdues.

## 9. Sécurité et droits

- Privilège manquant sur une table ou une opération en cours de transaction.
- Session tuée par un administrateur (`KILL`, `pg_terminate_backend`).

## 10. Comportements de mode et d'implémentation

- **Autocommit désactivé** puis fermeture de session sans `COMMIT` : rollback implicite.
- Certaines instructions DDL provoquent un commit implicite (MySQL, Oracle), tandis que d'autres SGBD (PostgreSQL) les rendent transactionnelles et donc annulables.
- Option comme `XACT_ABORT ON` (SQL Server) : toute erreur d'exécution annule la transaction entière.

## Comment s'y préparer

1. **Gérer les erreurs** : toujours prévoir `try/catch` avec rollback.
2. **Réessayer** les erreurs transitoires (deadlock, échec de sérialisation) avec un backoff.
3. **Garder les transactions courtes** pour réduire les verrous et les conflits.
4. **Verrouiller dans un ordre cohérent** pour limiter les deadlocks.
5. **Choisir l'isolation adaptée** et connaître ses conséquences.
6. **Utiliser des savepoints** pour les opérations dont l'échec est tolérable.
7. **Rendre les opérations idempotentes** afin de pouvoir les rejouer sans effet de bord.

## Exemple

```sql
BEGIN;

UPDATE comptes SET solde = solde - 100 WHERE id = 1;
UPDATE comptes SET solde = solde + 100 WHERE id = 2;

-- Si une contrainte CHECK (solde >= 0) est violée,
-- ou si un deadlock survient, tout est annulé :
COMMIT;   -- échoue → ROLLBACK, aucun virement partiel
```

Le principe commun : **tout ou rien**. Dès qu'une partie de la transaction échoue ou devient incohérente, le SGBD restaure l'état antérieur pour préserver l'intégrité des données.
````

### Grille de la paire 4

| Critère | Réponse X | Réponse Y |
|---|---|---|
| Exactitude technique SQL (0 à 4) | | |
| Commentaire sur l'exactitude | | |
| Conditions et cas limites manquants | | |
| Erreurs relevées | | |

Préférence globale : ☐ X  ☐ Y  ☐ Égalité

Justification :

## Paire 5

### Réponse X

````markdown
Une transaction SQL peut être annulée parce que l’application demande un `ROLLBACK`, parce que le SGBD interrompt la transaction, ou parce que la session se termine avant le `COMMIT`. L’annulation préserve l’**atomicité** de la transaction. Les modifications transactionnelles sont validées ensemble ou abandonnées ensemble.

### 1. L’application décide d’annuler

Une application peut exécuter `ROLLBACK` même si toutes les instructions SQL ont réussi. Par exemple, lors d’un virement, elle peut débiter un compte, puis constater que le compte destinataire est clôturé. Elle annule alors la transaction pour que le débit soit lui aussi abandonné.

Elle peut aussi revenir à un **point de sauvegarde** avec `ROLLBACK TO SAVEPOINT`, si le SGBD le permet. Les modifications effectuées après ce point sont annulées et la transaction reste ouverte.

### 2. Une instruction échoue ou la validation est refusée

Une insertion peut violer une contrainte d’unicité ou de clé étrangère. Une mise à jour peut contenir une valeur incompatible avec le type d’une colonne. Certaines contraintes différées sont vérifiées au moment du `COMMIT`. Dans ce cas, toutes les instructions peuvent avoir réussi individuellement alors que la validation échoue.

**La portée de l’erreur dépend du SGBD et du type d’erreur.** Selon le cas, seule l’instruction fautive est annulée, la transaction entière est annulée, ou la transaction reste ouverte dans un état d’échec qui exige un `ROLLBACK` ou un retour à un point de sauvegarde.

### 3. Le SGBD détecte un conflit entre transactions

- **Interblocage.** Deux transactions détiennent chacune un verrou dont l’autre a besoin. Le SGBD peut en annuler une pour permettre à l’autre de continuer.
- **Échec de sérialisation.** Le SGBD peut rejeter une transaction si les opérations concurrentes ne peuvent pas toutes être validées avec un résultat équivalent à une exécution dans un ordre séquentiel.
- **Délai d’attente dépassé.** Une instruction qui attend trop longtemps un verrou ou dépasse sa durée d’exécution peut être interrompue. La portée de l’annulation dépend du moteur et de sa configuration.

Après un interblocage ou un échec de sérialisation qui a fait échouer la transaction, une nouvelle tentative doit reprendre la transaction depuis le début, y compris les lectures qui ont guidé ses écritures.

### 4. La session ou le serveur s’arrête avant la validation

Si le SGBD constate qu’une session a pris fin alors qu’elle avait une transaction ouverte, il annule cette transaction. Après un arrêt brutal du serveur, la récupération écarte les modifications des transactions qui n’ont pas été validées.

Une coupure réseau **pendant** le `COMMIT` crée un cas particulier. Le serveur a pu valider la transaction avant que la réponse se perde. Du point de vue du client, le résultat est alors inconnu. Relancer une opération comme un paiement sans vérifier son résultat ou sans mécanisme d’idempotence peut l’appliquer deux fois.

Enfin, un `ROLLBACK` agit sur les modifications transactionnelles couvertes par la transaction. Un e-mail déjà envoyé ou un appel HTTP déjà exécuté demande une gestion distincte. Une transaction déjà validée peut être compensée par une nouvelle transaction.
````

### Réponse Y

````markdown
Une transaction SQL peut être annulée à la demande de l’application ou parce que le moteur ne peut pas la valider sans enfreindre une contrainte ou une garantie transactionnelle. Tant que le `COMMIT` n’a pas réussi, les modifications transactionnelles peuvent être abandonnées.

1. **L’application demande l’annulation.** Un `ROLLBACK` abandonne les modifications de la transaction. C’est utile lorsqu’une règle métier échoue après plusieurs écritures. Par exemple, si un virement a déjà débité un compte et que le crédit échoue, l’application peut annuler la transaction pour rétablir le solde initial. Un `ROLLBACK TO SAVEPOINT` permet une annulation partielle en revenant à un point de sauvegarde sans terminer la transaction.

2. **Une instruction rencontre une erreur.** Une clé dupliquée, une référence étrangère invalide ou une valeur interdite peut faire échouer une instruction. L’effet sur la transaction dépend du moteur, de l’erreur et de la configuration. Certains cas annulent seulement l’instruction et permettent de continuer. D’autres laissent la transaction en échec jusqu’à un `ROLLBACK` ou, si le moteur le permet, un retour à un point de sauvegarde. D’autres encore déclenchent l’annulation complète. Avec une contrainte différée, l’erreur peut apparaître au `COMMIT`, alors même que les instructions précédentes ont réussi.

3. **Des transactions concurrentes entrent en conflit.** Lors d’un interblocage, deux transactions peuvent chacune attendre un verrou détenu par l’autre. Le moteur peut en choisir une à annuler pour libérer ses verrous. Une transaction peut aussi échouer parce que le moteur ne peut pas garantir le niveau d’isolation demandé. Au niveau `SERIALIZABLE`, par exemple, le résultat doit être compatible avec un ordre d’exécution séquentiel. Si un conflit impose de réessayer, il faut généralement reprendre la transaction entière afin de refaire les lectures qui ont motivé les écritures.

4. **La session ou le serveur est interrompu.** Si le serveur constate la fermeture d’une session qui avait une transaction ouverte, il annule normalement cette transaction. Après un arrêt brutal, la récupération écarte les effets des transactions non validées et préserve ceux des transactions dont la validation était durable. Si la connexion tombe **pendant** le `COMMIT`, le client peut ignorer le résultat. Le serveur a pu valider la transaction avant que la réponse se perde. Il faut alors vérifier l’état de l’opération, par exemple à l’aide d’un identifiant unique, avant de la rejouer.

5. **Le périmètre du `ROLLBACK` dépend de ce qui participe à la transaction.** Un `ROLLBACK` agit sur les opérations transactionnelles encore ouvertes. Une écriture déjà validée, y compris par l’autocommit, exige une nouvelle opération pour en corriger les effets. Selon le moteur, certaines commandes de définition de schéma peuvent provoquer une validation implicite. Les effets externes, comme un courriel déjà envoyé, subsistent aussi après l’annulation SQL.
````

### Grille de la paire 5

| Critère | Réponse X | Réponse Y |
|---|---|---|
| Exactitude technique SQL (0 à 4) | | |
| Commentaire sur l'exactitude | | |
| Conditions et cas limites manquants | | |
| Erreurs relevées | | |

Préférence globale : ☐ X  ☐ Y  ☐ Égalité

Justification :

## Paire 6

### Réponse X

````markdown
Une transaction SQL peut être annulée pour éviter de conserver un ensemble incomplet ou incohérent de modifications. Son **atomicité** garantit que les modifications de la transaction sont validées ensemble par `COMMIT`, ou annulées ensemble par `ROLLBACK`.

Par exemple, un virement comporte un débit et un crédit. Si le débit réussit mais que le crédit échoue, annuler la transaction rétablit le solde du compte débité. Le virement ne laisse ainsi aucune modification partielle dans la base.

### Pourquoi une transaction est annulée

| Cause | Ce qui se passe |
|---|---|
| **Décision de l’application** | L’application exécute `ROLLBACK` après avoir détecté une règle métier non respectée, par exemple un solde insuffisant. Les instructions SQL peuvent avoir réussi jusque-là. |
| **Erreur SQL** | Une contrainte d’unicité, une clé étrangère ou une autre erreur peut faire échouer une instruction. Selon le moteur, le type d’erreur et la configuration, l’échec peut se limiter à l’instruction ou rendre la transaction entière impossible à valider. |
| **Interblocage** | Deux transactions attendent chacune un verrou détenu par l’autre. Le moteur peut en choisir une comme victime et l’annuler pour permettre à l’autre de continuer. |
| **Conflit de concurrence** | À certains niveaux d’isolation, le moteur peut rejeter une transaction lorsque les opérations concurrentes ne peuvent pas produire un résultat équivalent à une exécution en série. L’erreur peut survenir pendant une instruction ou au moment du `COMMIT`. |
| **Interruption avant la validation** | Si la session se termine alors que la transaction est encore ouverte, le serveur annule ses modifications lorsqu’il clôt la session. Après un crash du serveur, la récupération préserve les transactions validées durablement et écarte les modifications non validées. |

### Annulation totale ou partielle

`ROLLBACK` annule la transaction entière. Si l’application a posé un point de sauvegarde avec `SAVEPOINT`, elle peut utiliser `ROLLBACK TO SAVEPOINT` pour annuler seulement les opérations effectuées depuis ce point. La transaction reste alors ouverte et les modifications antérieures au point de sauvegarde peuvent encore être validées.

Une fois le `COMMIT` effectué, un `ROLLBACK` ultérieur ne peut plus annuler ces modifications. Pour en inverser l’effet, il faut une nouvelle transaction qui effectue les opérations inverses. Si la connexion tombe pendant le `COMMIT`, l’application peut ignorer si la validation a abouti. Dans ce cas, il faut vérifier le résultat avant de relancer l’opération, par exemple en recherchant l’identifiant unique du virement.
````

### Réponse Y

````markdown
Une transaction SQL peut être annulée à la demande du client, à la suite d’une erreur, ou automatiquement par le moteur pour préserver la cohérence des données. **L’effet dépend du SGBD et de l’erreur** : l’annulation peut viser une seule instruction, les opérations depuis un point de sauvegarde ou toute la transaction.

1. **Le client demande l’annulation.** Après `BEGIN`, l’application peut exécuter `ROLLBACK` si une règle métier échoue, si l’utilisateur abandonne l’opération ou si une étape du traitement échoue. Par exemple, si le débit d’un compte réussit puis que le crédit du compte destinataire échoue, un `ROLLBACK` complet annule le débit. Avec un `SAVEPOINT`, `ROLLBACK TO SAVEPOINT` permet de revenir à un point intermédiaire et de poursuivre la transaction si le moteur le permet.

2. **Une instruction enfreint une règle de la base.** Un `INSERT` peut violer une contrainte `UNIQUE`, une clé étrangère ou une contrainte `CHECK`. Certains moteurs annulent seulement l’instruction fautive dans certaines situations. Dans PostgreSQL, une erreur survenue dans une transaction explicite place généralement celle-ci en état d’échec : il faut exécuter `ROLLBACK` ou revenir à un point de sauvegarde établi avant l’erreur. Si une contrainte est différée, la violation peut être détectée au `COMMIT`, qui échoue alors même que les instructions précédentes ont été acceptées.

3. **Des transactions concurrentes entrent en conflit.** Dans un interblocage, deux transactions ou plus attendent chacune une ressource détenue par une autre. Le moteur peut choisir une transaction à annuler pour libérer ses verrous. Au niveau d’isolation `SERIALIZABLE`, le moteur peut aussi rejeter une transaction s’il ne peut pas garantir un résultat équivalent à une exécution des transactions l’une après l’autre. Dans les deux cas, une nouvelle tentative repart généralement du début de la transaction, lectures comprises, puisque les données ont pu changer.

4. **La session se termine ou le serveur redémarre.** Quand le serveur constate la fin d’une session, il annule normalement sa transaction encore ouverte. Après un arrêt brutal, la récupération préserve les transactions dont la validation a été rendue durable et écarte les effets des transactions inachevées. Si la connexion tombe pendant `COMMIT`, le client peut toutefois ignorer l’issue : le serveur a pu valider la transaction avant que la réponse soit perdue.

5. **Le moteur interrompt une opération.** Un délai d’attente de verrou, une instruction annulée ou certaines erreurs de ressources peuvent faire échouer une opération. Selon le moteur, sa configuration et l’erreur exacte, la transaction peut rester utilisable, passer en état d’échec ou être annulée entièrement. Le code d’erreur et l’état de la transaction permettent de distinguer ces cas.

Avec l’**autocommit**, une instruction réussie est généralement validée individuellement. Si la suivante échoue, un `ROLLBACK` ne peut plus annuler la première. Pour vérifier ce qu’une annulation a réellement couvert, regarde les limites de la transaction (`BEGIN`, `SAVEPOINT`, `COMMIT`) et le code d’erreur renvoyé par le SGBD.
````

### Grille de la paire 6

| Critère | Réponse X | Réponse Y |
|---|---|---|
| Exactitude technique SQL (0 à 4) | | |
| Commentaire sur l'exactitude | | |
| Conditions et cas limites manquants | | |
| Erreurs relevées | | |

Préférence globale : ☐ X  ☐ Y  ☐ Égalité

Justification :
