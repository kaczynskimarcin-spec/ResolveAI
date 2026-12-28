"""Read-only demo evaluation, no generation API or updates to operational records."""
import argparse
import json
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.config import get_database_url
from app.services.evaluation import evaluate_demo
from scripts.seed_demo import DATABASE, demo_url


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',default=DATABASE)
    parser.add_argument('--mode',choices=('text','hybrid_demo'),default='text')
    parser.add_argument('--predictions',type=Path,help='Optional independently generated JSON list, never sent to any model')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    engine=create_engine(demo_url(get_database_url(),args.database))
    try:
        imported=json.loads(args.predictions.read_text(encoding='utf-8')) if args.predictions else None
        with Session(engine) as session:
            session.execute(text('SET TRANSACTION READ ONLY'))
            report=evaluate_demo(session,mode=args.mode,predictions=imported)
        data=json.dumps(report,ensure_ascii=False,indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(data+'\n',encoding='utf-8')
        else: print(data)
    finally: engine.dispose()


if __name__=='__main__':
    try: main()
    except Exception: raise SystemExit('Evaluation stopped. Check demo database and prediction format; no credentials printed.')
