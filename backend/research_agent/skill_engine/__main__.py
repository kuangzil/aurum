import argparse
import json

from backend.config import Settings
from backend.research_agent.skill_engine.config import SkillSettings
from backend.research_agent.skill_engine.retrieval.cross_encoder import CrossEncoderRanker
from backend.research_agent.skill_engine.retrieval.pipeline import Pipeline
from backend.research_agent.skill_engine.storage.registry import Registry
from backend.research_agent.storage.embeddings import LocalEmbeddings
from backend.research_agent.storage.sqlite import Database


def main():
    parser = argparse.ArgumentParser(description='Inspect, activate and retrieve Research Agent skills')
    commands = parser.add_subparsers(dest='command', required=True)
    listing = commands.add_parser('list')
    listing.add_argument('--status', choices=['candidate', 'active'])
    for command in ('show', 'activate'):
        subcommand = commands.add_parser(command)
        subcommand.add_argument('skill_id')
    commands.add_parser('sync')
    retrieval = commands.add_parser('retrieve')
    retrieval.add_argument('query')
    retrieval.add_argument('--tool', action='append', default=[])
    retrieval.add_argument('--facts', type=json.loads, default={})
    args = parser.parse_args()
    settings, config = Settings(), SkillSettings()
    registry = Registry(Database(settings.sqlite_path), config.directory, LocalEmbeddings(settings.memory_embedding_model))
    registry.sync()
    if args.command == 'list':
        skills = [registry.get(row['skill_id']).metadata() for row in registry.records()
                  if args.status is None or row['status'] == args.status]
        print(json.dumps(skills, ensure_ascii=False, indent=2))
    elif args.command == 'show':
        print(registry.path(registry.get(args.skill_id)).read_text(encoding='utf-8'))
    elif args.command == 'activate':
        print(registry.activate(args.skill_id))
    elif args.command == 'sync':
        print(json.dumps({'indexed': len(registry.records())}))
    elif args.command == 'retrieve':
        pipeline = Pipeline(registry, CrossEncoderRanker(settings.memory_reranker_model), config)
        print(json.dumps(pipeline.retrieve(args.query, set(args.tool), args.facts), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
