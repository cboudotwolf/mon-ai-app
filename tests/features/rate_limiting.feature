# language: fr

Fonctionnalité: Rate limiting des requêtes API
  En tant qu'administrateur de l'API
  Je veux limiter le nombre de requêtes par utilisateur
  Afin de protéger le service contre les abus et assurer l'équité

  Contexte:
    Étant donné un service Redis opérationnel
    Et un rate limiter configuré à 5 requêtes par fenêtre de 60 secondes

  Scénario: Requêtes dans la limite autorisée
    Étant donné l'identifiant "user_allowed"
    Quand j'envoie 5 requêtes successives pour "user_allowed"
    Alors chaque requête est autorisée
    Et le nombre de requêtes restantes est 0

  Scénario: Quota dépassé bloque les requêtes supplémentaires
    Étant donné l'identifiant "user_blocked"
    Et 5 requêtes déjà envoyées pour "user_blocked"
    Quand j'envoie une requête supplémentaire pour "user_blocked"
    Alors la requête est refusée
    Et le nombre de requêtes restantes est 0

  Scénario: Identifiant avec caractères spéciaux rejeté
    Quand je tente de rate limiter l'identifiant "user/../../admin"
    Alors une erreur ValueError est levée
    Et le message contient "Invalid rate limit identifier"

  Scénario: Reset du compteur après expiration
    Étant donné l'identifiant "user_reset"
    Et 5 requêtes déjà envoyées pour "user_reset"
    Quand la fenêtre de 60 secondes expire
    Et j'envoie une requête pour "user_reset"
    Alors la requête est autorisée
    Et le nombre de requêtes restantes est 4

  Scénario: Compteurs séparés par identifiant
    Étant donné l'identifiant "user_a"
    Et l'identifiant "user_b"
    Quand j'envoie 5 requêtes pour "user_a"
    Et j'envoie 1 requête pour "user_b"
    Alors la requête pour "user_a" est refusée
    Et la requête pour "user_b" est autorisée
