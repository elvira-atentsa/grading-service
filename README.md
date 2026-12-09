# CampusConnect Grading Service

Microservice de gestion des notes, barèmes d'évaluation, réclamations et relevés académiques, structuré selon **Domain-Driven Design (DDD)**, **Clean Architecture** et **FastAPI**.

## Architecture

Le projet sépare les responsabilités en couches explicites :

- **Domaine (`app/domain/`)** : entités (`GradeSheet`, `Evaluation`, `GradingScheme`, `Claim`, `Transcript`), objets-valeur (`Score`, `Weight`), stratégies de calcul selon le type d'UE, machine d'états (`OPEN`, `SUBMITTED`, `PUBLISHED`, `LOCKED`) et règles métier (calcul décimal exact, verrouillage après publication, réouverture sur réclamation acceptée).
- **Application (`app/services/`)** : orchestration des cas d'usage (`GradingSchemeService`, `GradeEntryService`, `SheetWorkflowService`, `ClaimService`, `TranscriptService`, `AuditService`, `OutboxRelayService`).
- **Infrastructure & Persistance (`app/models/`, `app/repositories/`, `app/database/`)** : modèles SQLAlchemy 2.0, dépôts avec verrouillage optimiste (`version`), journal d'audit (`grade_audit_logs`), table Outbox (`outbox_events`) et déduplication des événements entrants (`processed_events`).
- **API REST (`app/api/`, `app/main.py`)** : schémas Pydantic v2, injection de dépendances, extraction de l'acteur (`X-Actor-Id`, `X-Actor-Role`), traduction des exceptions métier vers HTTP (`403`, `404`, `409`, `422`) et endpoint `/health`.

## Variables d'environnement

| Variable | Description | Valeur par défaut |
| :--- | :--- | :--- |
| `DATABASE_URL` | Chaîne de connexion SQLAlchemy (PostgreSQL en production, SQLite en local) | `sqlite:///./grade_dev.db` |

Exemple sous PowerShell avec PostgreSQL :

```powershell
$env:DATABASE_URL="postgresql+psycopg2://user:password@localhost:5432/campusconnect_grades"
Endpoints principaux (/api/v1/grades)
PUT /api/v1/grades/schemes/{course_id} — Créer ou mettre à jour le barème d'une UE (ADMIN).

POST /api/v1/grades/sheets — Créer une fiche de notes (student_id, course_id, academic_year).

POST /api/v1/grades/sheets/{sheet_id}/evaluations — Saisir ou mettre à jour une évaluation (CC, TP, EXAM, absence) avec expected_version (TEACHER).

POST /api/v1/grades/sheets/{sheet_id}/submit — Soumettre une fiche pour publication (TEACHER).

POST /api/v1/grades/publish — Publier les fiches d'un cours/année, calculer moyennes et crédits, et émettre les événements Outbox (ADMIN).

POST /api/v1/grades/claims — Déposer une réclamation sur une fiche publiée.

POST /api/v1/grades/claims/{claim_id}/decision — Accepter ou rejeter une réclamation (et réouvrir la fiche si acceptée).

GET /api/v1/grades/transcripts/{student_id}?academic_year=2026-2027 — Générer/récupérer le relevé de notes.

GET /health — Vérification de disponibilité du service.

Commandes utiles
Lancer les tests
PowerShell
pytest -v
Migrations Alembic
PowerShell
alembic current
alembic check
alembic revision --autogenerate -m "description"
alembic upgrade head
Démarrer l'API en développement
PowerShell
uvicorn app.main:app --reload