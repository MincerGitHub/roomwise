from .raster2seq import build


def build_model(args, train=False, tokenizer=None):
    if not args.poly2seq:
        raise ValueError("Raster2Graph checkpoint requires polygon sequence inference")
    return build(args, train, tokenizer=tokenizer)
