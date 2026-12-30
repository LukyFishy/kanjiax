"""Vercel 商品列表和详情入口。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from web import GoodsHandler


class handler(GoodsHandler):
    pass
