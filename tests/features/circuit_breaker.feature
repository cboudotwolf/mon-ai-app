# language: fr

Fonctionnalité: Circuit breaker pour les services externes
  En tant qu'architecte système
  Je veux un circuit breaker sur les appels aux services externes
  Afin d'éviter la propagation des pannes et permettre la dégradation gracieuse

  Contexte:
    Étant donné un circuit breaker avec failure_threshold=3
    Et recovery_timeout=30 secondes
    Et success_threshold=2

  Scénario: Appels normaux en état CLOSED
    Étant donné un service externe qui répond avec succès
    Quand j'appelle le service 1 fois
    Alors le circuit est en état CLOSED
    Et le compteur d'échecs est 0
    Et le résultat est "ok"

  Scénario: Circuit passe en OPEN après le seuil d'échecs
    Étant donné un service externe qui échoue systématiquement
    Quand j'appelle le service 3 fois
    Alors le circuit est en état OPEN
    Et le compteur d'échecs est 3

  Scénario: Rejet des appels quand circuit OPEN
    Étant donné un service externe qui échoue systématiquement
    Et 3 appels échoués
    Quand j'appelle le service une 4ème fois
    Alors une erreur CircuitBreakerError est levée
    Et le message contient "is OPEN"

  Scénario: Transition vers HALF_OPEN après recovery_timeout
    Étant donné un service externe qui échoue systématiquement
    Et 3 appels échoués
    Et le circuit en état OPEN
    Quand j'attends 30 secondes
    Alors le circuit est en état HALF_OPEN

  Scénario: Retour en CLOSED après succès successifs en HALF_OPEN
    Étant donné un service externe qui répond avec succès
    Et le circuit en état HALF_OPEN
    Quand j'appelle le service 2 fois avec succès
    Alors le circuit est en état CLOSED
    Et le compteur d'échecs est 0

  Scénario: Retour en OPEN après échec en HALF_OPEN
    Étant donné un service externe qui échoue systématiquement
    Et le circuit en état HALF_OPEN
    Quand j'appelle le service 1 fois
    Alors le circuit est en état OPEN

  Scénario: Reset manuel du circuit breaker
    Étant donné un service externe qui échoue systématiquement
    Et 3 appels échoués
    Et le circuit en état OPEN
    Quand je réinitialise manuellement le circuit
    Alors le circuit est en état CLOSED
    Et le compteur d'échecs est 0
    Et le compteur de succès est 0
