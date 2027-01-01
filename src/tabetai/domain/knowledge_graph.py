"""Join catalog identities for discovery. Keep unaligned concepts in their own namespaces."""
from collections import defaultdict
import unicodedata


def _fold(text):
    return unicodedata.normalize("NFKC", text).strip().casefold()


class KnowledgeGraph:
    """A local reference index. No graph edge implies availability or dietary safety."""

    def __init__(self, vocabulary, names, topology, recipes, crosswalk):
        self.vocabulary = vocabulary
        self.names = names
        self.nodes = {row["id"]: row for row in topology["nodes"]}
        self.edges = topology["edges"]
        self.neighbors = defaultdict(list)
        self.recipes = recipes
        self.labels = defaultdict(set)
        self.links = {}
        for key, row in names.items():
            for label in row["labels"].values():
                if label:
                    self.labels[_fold(label)].add(key)
        # The approved map determines same-identity joins, not a shared
        # spelling. Keep related, broader, narrower and different IDs apart.
        equivalents = {row["old"]: key for key, row in crosswalk.items()
                       if row["relation"] == "same" and key in vocabulary.entities}
        for edge in self.edges:
            self.neighbors[edge["from"]].append(edge)
            self.neighbors[edge["to"]].append(edge)
        for key, node in self.nodes.items():
            if node["type"] not in ("ingredient", "dish"):
                continue
            labels = node["label"].values()
            candidates = set()
            for label in labels:
                candidates.update(self.labels.get(_fold(label), ()))
            kinds = ("ingredient:",) if node["type"] == "ingredient" else (
                "dish_family:", "dish_variant:", "beverage:", "venue_format:")
            candidates = {c for c in candidates if c.startswith(kinds)}
            exact = [c for c in candidates if c.split(":", 1)[1] == key.split(":", 1)[1]]
            match = exact[0] if len(exact) == 1 else next(iter(candidates)) if len(candidates) == 1 else None
            self.links[key] = (match, equivalents.get(match))

    def resolve(self, term, market):
        key = self.vocabulary.identify(term, market)
        if key not in self.vocabulary.entities:
            key = None
        lexical = self.labels.get(_fold(term), set())
        nodes = [node for node, (name, entity) in self.links.items()
                 if (entity == key if key else len(lexical) == 1 and name in lexical)]
        return {"entity": key, "names": sorted(lexical), "nodes": nodes,
                "edges": [edge for edge in self.edges if edge["from"] in nodes or edge["to"] in nodes],
                "recipe": self.recipes.get(key)}
