# language: fr

Fonctionnalité: Recherche d'utilisateurs et de documents
  En tant qu'utilisateur authentifié
  Je veux rechercher des documents et utilisateurs par mot-clé
  Afin de trouver rapidement le contenu pertinent sans interroger directement la base

  Scénario: Recherche retourne des résultats correspondants — nominal
    Étant donné un service PostgreSQL opérationnel avec 3 utilisateurs "alice"
    Et un service Redis opérationnel
    Et un circuit breaker en état CLOSED
    Et un service externe d'enrichissement disponible
    Quand je recherche "alice" avec page=1 et page_size=10
    Alors le statut HTTP est 200
    Et le champ "total" est égal à 3
    Et le champ "users" contient 3 éléments
    Et le champ "cache_hit" est false
    Et le champ "latency_ms" est inférieur à 100

  Scénario: Recherche avec requête invalide — erreur
    Quand je recherche une chaîne vide avec page=1 et page_size=10
    Alors le statut HTTP est 422
    Et le champ "detail" contient "min_length"
    Quand je recherche une chaîne de 201 caractères avec page=1 et page_size=10
    Alors le statut HTTP est 422
    Et le champ "detail" contient "max_length"
    Quand je recherche "test" avec page=0 et page_size=10
    Alors le statut HTTP est 422
    Et le champ "detail" contient "greater than or equal to 1"

  Scénario: Service externe indisponible — dégradation gracieuse
    Étant donné un service PostgreSQL opérationnel avec 2 utilisateurs "degraded"
    Et un service Redis opérationnel
    Et un circuit breaker en état CLOSED
    Et un service externe d'enrichissement indisponible
    Quand je recherche "degraded" avec page=1 et page_size=10
    Alors le statut HTTP est 200
    Et le champ "total" est supérieur ou égal à 2
    Et le champ "cache_hit" est false
    Et le champ "latency_ms" est inférieur à 3000
    Quand je recherche "degraded" avec page=1 et page_size=10
    Alors le statut HTTP est 200
    Et le circuit breaker est en état OPEN
    Et le champ "latency_ms" est inférieur à 50
