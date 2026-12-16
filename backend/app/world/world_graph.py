from backend.app.schemas.world import WorldEntity, WorldRelation


def graph_summary(entities: list[WorldEntity], relations: list[WorldRelation]) -> dict:
    return {
        "entity_count": len(entities),
        "relation_count": len(relations),
    }
