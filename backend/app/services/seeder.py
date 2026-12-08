"""Idempotent deterministic seeder for BidForge reference data.

Populates:
  1. ApprovedArchitecture catalog (Phase 4 recommendations)
  2. Consultants + Skills + hourly rates (Phase 5 staffing & Phase 6 pricing)
  3. HistoricalBidOutcome corpus (Phase 6 deterministic calibration loop)
"""

from faker import Faker
from sqlalchemy.orm import Session

from app.config import settings
from app.models.reference import (
    ApprovedArchitecture,
    Consultant,
    ConsultantSkill,
    HistoricalBidOutcome,
    Skill,
)

_APPROVED_ARCHITECTURES: list[tuple[str, str, str]] = [
    ("Next.js", "frontend", "SSR/App Router React framework for enterprise web portals"),
    ("React", "frontend", "Component-driven UI library with broad team familiarity"),
    ("TypeScript", "frontend", "Static type safety for large frontend codebases"),
    ("Tailwind CSS", "frontend", "Utility-first styling with consistent design tokens"),
    ("FastAPI", "backend", "Async Python API framework with native Pydantic validation"),
    ("Python 3.11", "backend", "Primary backend & AI orchestration runtime"),
    ("Node.js", "backend", "Event-driven runtime for lightweight BFF/API services"),
    ("Go", "backend", "High-throughput microservices for latency-critical paths"),
    ("PostgreSQL", "database", "ACID-compliant relational store for transactional workloads"),
    ("Redis", "database", "In-memory cache, rate-limiting, and pub/sub store"),
    ("ChromaDB", "database", "Embedded vector store for document RAG pipelines"),
    ("SQLite (WAL)", "database", "Zero-ops embedded relational DB for single-node deployments"),
    ("AWS ECS", "infra", "Managed container orchestration with low operational overhead"),
    ("Kubernetes", "infra", "Multi-region container orchestration for enterprise scale"),
    ("Terraform", "infra", "Declarative Infrastructure-as-Code for reproducible environments"),
    ("GitHub Actions", "infra", "CI/CD pipelines with automated eval and lint gates"),
    ("OAuth 2.0 / OIDC", "security", "Standardized SSO and token-based authentication"),
    ("HashiCorp Vault", "security", "Centralized secrets management and key rotation"),
]

_ROLES_AND_SKILLS: list[tuple[str, float, list[str]]] = [
    ("Lead Solutions Architect", 195.0, ["FastAPI", "PostgreSQL", "AWS ECS", "Terraform", "OAuth 2.0 / OIDC"]),
    ("Senior Backend Engineer", 155.0, ["FastAPI", "Python 3.11", "PostgreSQL", "Redis", "ChromaDB"]),
    ("Staff Frontend Engineer", 160.0, ["Next.js", "React", "TypeScript", "Tailwind CSS"]),
    ("DevOps & Cloud Engineer", 165.0, ["AWS ECS", "Kubernetes", "Terraform", "GitHub Actions"]),
    ("AI / ML Engineer", 175.0, ["Python 3.11", "FastAPI", "ChromaDB", "LangGraph"]),
    ("Security Engineer", 180.0, ["OAuth 2.0 / OIDC", "HashiCorp Vault", "Terraform", "AWS ECS"]),
    ("Full-Stack Engineer", 140.0, ["Next.js", "TypeScript", "FastAPI", "PostgreSQL"]),
    ("QA Automation Lead", 120.0, ["Python 3.11", "GitHub Actions", "TypeScript"]),
]

_HISTORICAL_OUTCOMES: list[tuple[str, str, float, float, int, int]] = [
    # (domain, category, est_hrs, act_hrs, est_pts, act_pts)
    ("healthcare", "backend", 120.0, 156.0, 21, 27),
    ("healthcare", "backend", 80.0, 100.0, 13, 16),
    ("healthcare", "backend", 160.0, 192.0, 29, 35),
    ("healthcare", "security", 60.0, 78.0, 10, 13),
    ("fintech", "backend", 140.0, 168.0, 24, 29),
    ("fintech", "backend", 100.0, 115.0, 18, 21),
    ("fintech", "backend", 200.0, 230.0, 34, 39),
    ("fintech", "infra", 90.0, 108.0, 15, 18),
    ("logistics", "backend", 110.0, 132.0, 20, 24),
    ("logistics", "frontend", 80.0, 76.0, 13, 12),
    ("logistics", "frontend", 100.0, 95.0, 18, 17),
    ("logistics", "frontend", 60.0, 58.0, 10, 10),
    ("ecommerce", "frontend", 90.0, 99.0, 15, 17),
    ("ecommerce", "infra", 70.0, 84.0, 12, 14),
    ("ecommerce", "backend", 130.0, 143.0, 21, 23),
]


def seed_approved_architectures(db: Session) -> int:
    existing = {row[0] for row in db.query(ApprovedArchitecture.name).all()}
    added = 0
    for name, category, rationale in _APPROVED_ARCHITECTURES:
        if name in existing:
            continue
        db.add(
            ApprovedArchitecture(
                name=name,
                category=category,
                approved=True,
                rationale=rationale,
            )
        )
        added += 1
    return added


def seed_consultants(db: Session, count: int = 20) -> int:
    existing_count = db.query(Consultant).count()
    if existing_count >= count:
        return 0

    fake = Faker()
    fake.seed_instance(settings.faker_seed)

    # Pre-load all skills in 1 query to avoid N+1 lookups inside the loop
    skill_cache: dict[str, Skill] = {
        s.name: s for s in db.query(Skill).all()
    }
    all_skill_names = {sk for _, _, skills in _ROLES_AND_SKILLS for sk in skills}
    for skill_name in sorted(all_skill_names):
        if skill_name not in skill_cache:
            skill_obj = Skill(name=skill_name)
            db.add(skill_obj)
            skill_cache[skill_name] = skill_obj
    db.flush()  # Populate Skill IDs in a single round-trip

    to_create = count - existing_count
    for i in range(to_create):
        role, base_rate, role_skills = _ROLES_AND_SKILLS[i % len(_ROLES_AND_SKILLS)]
        name = fake.name()
        handle = name.lower().replace(" ", "-").replace(".", "")
        active_projects = fake.random_int(min=0, max=2)
        availability = max(20, 100 - active_projects * 30)

        consultant = Consultant(
            name=name,
            role=role,
            hourly_rate_usd=base_rate,
            availability_pct=availability,
            active_projects_count=active_projects,
            github_handle=handle,
        )
        db.add(consultant)
        db.flush()

        for sk_name in role_skills:
            db.add(
                ConsultantSkill(
                    consultant_id=consultant.id,
                    skill_id=skill_cache[sk_name].id,
                    proficiency=fake.random_int(min=3, max=5),
                )
            )
    return to_create


def seed_historical_outcomes(db: Session) -> int:
    if db.query(HistoricalBidOutcome).count() > 0:
        return 0
    for domain, category, est_hrs, act_hrs, est_pts, act_pts in _HISTORICAL_OUTCOMES:
        db.add(
            HistoricalBidOutcome(
                domain=domain,
                category=category,
                estimated_hours=est_hrs,
                actual_hours=act_hrs,
                estimated_points=est_pts,
                actual_points=act_pts,
            )
        )
    return len(_HISTORICAL_OUTCOMES)


def seed_all(db: Session) -> dict[str, int]:
    """Seed all reference tables atomically in a single transaction."""
    arch_added = seed_approved_architectures(db)
    consultants_added = seed_consultants(db)
    outcomes_added = seed_historical_outcomes(db)
    db.commit()
    return {
        "approved_architectures": arch_added,
        "consultants": consultants_added,
        "historical_outcomes": outcomes_added,
    }
