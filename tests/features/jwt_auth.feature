# language: fr

Fonctionnalité: Authentification par JWT
  En tant qu'utilisateur du système
  Je veux obtenir et utiliser un token JWT
  Afin d'accéder aux ressources protégées de manière sécurisée

  Contexte:
    Étant donné une clé secrète JWT valide de 32 caractères minimum
    Et un algorithme RS256 configuré

  Scénario: Création et décodage d'un token valide
    Quand je crée un token avec payload {"sub": "user123", "role": "admin"}
    Alors le token est une chaîne non vide
    Quand je décode le token
    Alors le champ "sub" est égal à "user123"
    Et le champ "role" est égal à "admin"
    Et le champ "exp" est présent
    Et le champ "iat" est présent
    Et le champ "nbf" est présent

  Scénario: Token expiré rejeté
    Quand je crée un token avec expires_delta=-1 seconde
    Alors le décodage du token lève HTTPException 401
    Et le message est "Token expired"

  Scénario: Token avec nbf dans le futur rejeté
    Quand je crée un token avec nbf dans 1 heure
    Alors le décodage du token lève HTTPException 401
    Et le message est "Token not yet valid"

  Scénario: Token avec signature invalide rejeté
    Quand je décode le token "header.payload.signature"
    Alors le décodage du token lève HTTPException 401
    Et le message est "Invalid token"

  Scénario: Token ne révèle pas la cause de l'échec
    Quand je décode le token "token_malformé"
    Alors le message d'erreur ne contient pas "expired"
    Et le message d'erreur ne contient pas "signature"

  Scénario: Token avec clé secrète trop courte rejeté
    Quand je configure JWT_SECRET_KEY avec "short"
    Alors une erreur ValidationError est levée
    Et le message contient "at least 32 characters"
