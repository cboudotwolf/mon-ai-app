# language: fr

Fonctionnalité: Recherche d'utilisateurs et de documents
  En tant qu'utilisateur authentifié
  Je veux rechercher des documents et utilisateurs
  Afin de trouver rapidement le contenu pertinent

  Contexte:
    Étant donné un service PostgreSQL opérationnel
    Et un service Redis opérationnel
    Et un circuit breaker en état CLOSED

  Scénario: Recherche retourne des résultats correspondants
    Étant donné 3 utilisateurs avec username contenant "alice"
    Et 2 documents avec titre contenant "alice"
    Quand je recherche "alice" avec page=1 et page_size=10
    Alors le statut HTTP est 200
    Et le champ "total" est égal à 5
    Et le champ "users" contient 3 éléments
    Et le champ "documents" contient 2 éléments
    Et le champ "cache_hit" est false
    Et le champ "latency_ms" est inférieur à 100

  Scénario: Recherche avec résultat en cache
    Étant donné 3 utilisateurs avec username contenant "cached_user"
    Quand je recherche "cached_user" avec page=1 et page_size=10
    Alors le statut HTTP est 200
    Et le champ "cache_hit" est false
    Quand je recherche "cached_user" avec page=1 et page_size=10
    Alors le statut HTTP est 200
    Et le champ "cache_hit" est true
    Et le champ "latency_ms" est inférieur à 10

  Scénario: Recherche ne retourne aucun résultat
    Étant donné 0 utilisateurs avec username contenant "xyz_nonexistent"
    Et 0 documents avec titre contenant "xyz_nonexistent"
    Quand je recherche "xyz_nonexistent" avec page=1 et page_size=10
    Alors le statut HTTP est 200
    Et le champ "total" est égal à 0
    Et le champ "users" contient 0 éléments
    Et le champ "documents" contient 0 éléments

  Scénario: Recherche avec requête vide
    Quand je recherche "" avec page=1 et page_size=10
    Alors le statut HTTP est 422
    Et le champ "detail" contient "min_length"

  Scénario: Recherche avec requête trop longue
    Quand je recherche une chaîne de 201 caractères avec page=1 et page_size=10
    Alors le statut HTTP est 422
    Et le champ "detail" contient "max_length"

  Scénario: Recherche avec page_size au-delà du maximum
    Étant donné 5 utilisateurs avec username contenant "test"
    Quand je recherche "test" avec page=1 et page_size=101
    Alors le statut HTTP est 422
    Et le champ "detail" contient "less than or equal to 100"

  Scénario: Recherche avec pagination page=2
    Étant donné 25 utilisateurs avec username contenant "paginated"
    Quand je recherche "paginated" avec page=1 et page_size=10
    Alors le statut HTTP est 200
    Et le champ "total" est supérieur ou égal à 10
    Quand je recherche "paginated" avec page=2 et page_size=10
    Alors le statut HTTP est 200
    Et le champ "total" est supérieur ou égal à 10

  Scénario: Recherche utilisateur par ID existant
    Étant donné un utilisateur avec id=1 et username "user_one"
    Quand je récupère l'utilisateur avec id=1
    Alors le statut HTTP est 200
    Et le champ "username" est égal à "user_one"
    Et le champ "id" est égal à 1

  Scénario: Recherche utilisateur par ID inexistant
    Quand je récupère l'utilisateur avec id=99999
    Alors le statut HTTP est 404
    Et le champ "detail" est égal à "User not found"

  Scénario: Latence P95 sous le seuil de 100ms
    Étant donné 5 utilisateurs avec username contenant "perf"
    Quand j'exécute 20 recherches consécutives pour "perf"
    Alors le statut HTTP de chaque requête est 200
    Et la latence P50 est inférieure à 50ms
    Et la latence P95 est inférieure à 100ms
