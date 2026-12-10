"""Profil d'entreprise : configuration métier chargée depuis companies/<id>/company.yaml."""
from company.profile import CompanyProfile, EntityType, Metric, Term, get_profile, load_profile, reload_profile

__all__ = ["CompanyProfile", "EntityType", "Metric", "Term", "get_profile", "load_profile", "reload_profile"]
