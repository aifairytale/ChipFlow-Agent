async def main(args: Args) -> Output:
    import json

    return {"task": json.dumps(args.params, ensure_ascii=False)}