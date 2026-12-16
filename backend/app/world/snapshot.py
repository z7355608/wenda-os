from backend.app.schemas.world import WorldStateSnapshot


def snapshot_summary(snapshot: WorldStateSnapshot) -> dict:
    return {
        "snapshot_id": snapshot.snapshot_id,
        "run_id": snapshot.run_id,
        "goal_id": snapshot.goal_id,
        "entity_count": len(snapshot.entity_ids),
        "relation_count": len(snapshot.relation_ids),
    }
