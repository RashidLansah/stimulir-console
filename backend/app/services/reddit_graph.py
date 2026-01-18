"""
Reddit Graph Service

Provides programmatic subreddit discovery using the Map of Reddit data.
Data source: https://github.com/anvaka/map-of-reddit-data

The DOT file contains ~115K subreddits with weighted relationships based on
user overlap (Jaccard Similarity from 176M+ comments).
"""
import re
import os
import httpx
import asyncio
from pathlib import Path
from collections import defaultdict
from typing import Dict, List, Set, Tuple, Optional
from dataclasses import dataclass, field
import logging

logger = logging.getLogger(__name__)

# Data source
DOT_FILE_URL = "https://raw.githubusercontent.com/anvaka/map-of-reddit-data/main/graph/reddit-graph.dot"
CACHE_DIR = Path("/tmp/stimulir-cache")
CACHE_FILE = CACHE_DIR / "reddit-graph.dot"
CACHE_MAX_AGE_DAYS = 7  # Re-download after 7 days


@dataclass
class SubredditNode:
    """A subreddit node in the graph."""
    name: str
    outgoing: Dict[str, float] = field(default_factory=dict)  # name -> weight
    incoming: Dict[str, float] = field(default_factory=dict)  # name -> weight
    
    @property
    def total_weight(self) -> float:
        """Sum of all connection weights."""
        return sum(self.outgoing.values()) + sum(self.incoming.values())
    
    @property
    def connection_count(self) -> int:
        """Total unique connections (in + out)."""
        return len(set(self.outgoing.keys()) | set(self.incoming.keys()))


class RedditGraph:
    """
    In-memory graph of subreddit relationships.
    
    Usage:
        graph = RedditGraph()
        await graph.load()
        related = graph.find_related(['programming', 'webdev'], depth=2, min_weight=10.0)
    """
    
    def __init__(self):
        self.nodes: Dict[str, SubredditNode] = {}
        self._loaded = False
        self._loading_lock = asyncio.Lock()
        
    @property
    def loaded(self) -> bool:
        return self._loaded
    
    @property
    def node_count(self) -> int:
        return len(self.nodes)
    
    async def load(self, force_download: bool = False) -> None:
        """
        Load the graph data from cache or download.
        
        Args:
            force_download: If True, always download fresh data
        """
        async with self._loading_lock:
            if self._loaded and not force_download:
                return
            
            # Ensure cache directory exists
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            
            # Check if we need to download
            need_download = force_download or not CACHE_FILE.exists()
            
            if not need_download and CACHE_FILE.exists():
                # Check cache age
                import time
                file_age_days = (time.time() - CACHE_FILE.stat().st_mtime) / (60 * 60 * 24)
                if file_age_days > CACHE_MAX_AGE_DAYS:
                    need_download = True
                    logger.info(f"Cache is {file_age_days:.1f} days old, refreshing...")
            
            if need_download:
                await self._download_dot_file()
            
            # Parse the file
            await self._parse_dot_file()
            self._loaded = True
            logger.info(f"Reddit graph loaded: {len(self.nodes)} subreddits")
    
    async def _download_dot_file(self) -> None:
        """Download the DOT file from GitHub."""
        logger.info(f"Downloading Reddit graph from {DOT_FILE_URL}...")
        
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.get(DOT_FILE_URL, follow_redirects=True)
            response.raise_for_status()
            
            # Write to cache
            with open(CACHE_FILE, 'wb') as f:
                f.write(response.content)
        
        logger.info(f"Downloaded {CACHE_FILE.stat().st_size / 1024 / 1024:.1f} MB")
    
    async def _parse_dot_file(self) -> None:
        """Parse the DOT file and build the graph."""
        logger.info("Parsing Reddit graph...")
        
        # Pattern: "SubA" -> "SubB" ["weight"=XX.XX]
        edge_pattern = re.compile(r'"([^"]+)"\s*->\s*"([^"]+)"\s*\["weight"=([0-9.]+)\]')
        
        self.nodes.clear()
        edge_count = 0
        
        # Read file in chunks to avoid memory issues
        with open(CACHE_FILE, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                match = edge_pattern.search(line)
                if match:
                    source, target, weight_str = match.groups()
                    weight = float(weight_str)
                    
                    # Get or create source node
                    if source not in self.nodes:
                        self.nodes[source] = SubredditNode(name=source)
                    
                    # Get or create target node
                    if target not in self.nodes:
                        self.nodes[target] = SubredditNode(name=target)
                    
                    # Add edge (outgoing from source, incoming to target)
                    self.nodes[source].outgoing[target] = weight
                    self.nodes[target].incoming[source] = weight
                    edge_count += 1
        
        logger.info(f"Parsed {edge_count} edges between {len(self.nodes)} subreddits")
    
    def get_node(self, subreddit: str) -> Optional[SubredditNode]:
        """
        Get a subreddit node by name (case-insensitive search).
        
        Args:
            subreddit: Subreddit name (with or without r/ prefix)
            
        Returns:
            SubredditNode if found, None otherwise
        """
        # Clean the name
        name = subreddit.lower().strip()
        if name.startswith('r/'):
            name = name[2:]
        
        # Try exact match first
        if name in self.nodes:
            return self.nodes[name]
        
        # Case-insensitive search
        for node_name, node in self.nodes.items():
            if node_name.lower() == name:
                return node
        
        return None
    
    def find_related(
        self,
        seed_subreddits: List[str],
        depth: int = 2,
        min_weight: float = 10.0,
        max_results: int = 50,
        exclude_nsfw: bool = True,
    ) -> List[Dict]:
        """
        Find related subreddits starting from seed subreddits.
        
        Args:
            seed_subreddits: List of subreddit names to start from
            depth: How many hops to traverse (1 = direct connections only)
            min_weight: Minimum edge weight to consider
            max_results: Maximum number of results to return
            exclude_nsfw: Attempt to filter NSFW subreddits (heuristic-based)
            
        Returns:
            List of dicts with subreddit info, sorted by relevance score
        """
        if not self._loaded:
            raise RuntimeError("Graph not loaded. Call load() first.")
        
        # Normalize seed names and find valid seeds
        valid_seeds: Set[str] = set()
        for seed in seed_subreddits:
            node = self.get_node(seed)
            if node:
                valid_seeds.add(node.name)
        
        if not valid_seeds:
            return []
        
        # BFS traversal with scores
        visited: Set[str] = set(valid_seeds)
        scores: Dict[str, float] = defaultdict(float)
        paths: Dict[str, List[str]] = {}  # Track how we reached each node
        
        # Start with seeds at depth 0
        current_level = valid_seeds
        
        for current_depth in range(depth):
            next_level: Set[str] = set()
            depth_multiplier = 1.0 / (current_depth + 1)  # Closer = higher score
            
            for node_name in current_level:
                node = self.nodes.get(node_name)
                if not node:
                    continue
                
                # Check all connections (both outgoing and incoming)
                all_connections = {**node.outgoing, **node.incoming}
                
                for neighbor, weight in all_connections.items():
                    if weight < min_weight:
                        continue
                    
                    # Score based on weight and depth
                    connection_score = weight * depth_multiplier
                    
                    # Bonus if connected to multiple seeds
                    if neighbor in scores:
                        scores[neighbor] += connection_score * 1.5  # Bonus for multiple paths
                    else:
                        scores[neighbor] = connection_score
                    
                    # Track path if not visited
                    if neighbor not in visited:
                        visited.add(neighbor)
                        next_level.add(neighbor)
                        if neighbor not in paths:
                            paths[neighbor] = [node_name]
                        else:
                            paths[neighbor].append(node_name)
            
            current_level = next_level
        
        # Remove seeds from results
        for seed in valid_seeds:
            scores.pop(seed, None)
        
        # Apply NSFW filter (heuristic - not perfect)
        if exclude_nsfw:
            nsfw_patterns = [
                'porn', 'nsfw', 'xxx', 'nude', 'naked', 'sex', 'gone_wild',
                'gonewild', 'milf', 'teen', 'ass', 'tits', 'boobs', 'cum',
                'slut', 'whore', 'hentai', 'rule34', 'lewd', 'feet', 'onlyfans',
                'breeding', 'hotwife', 'cuck', 'bdsm', 'submissive', 'dom',
            ]
            filtered_scores = {}
            for name, score in scores.items():
                name_lower = name.lower()
                is_nsfw = any(pattern in name_lower for pattern in nsfw_patterns)
                if not is_nsfw:
                    filtered_scores[name] = score
            scores = filtered_scores
        
        # Sort by score and limit results
        sorted_results = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:max_results]
        
        # Build result list
        results = []
        for name, score in sorted_results:
            node = self.nodes.get(name)
            if not node:
                continue
            
            # Find which seeds led to this subreddit
            via_seeds = []
            if name in paths:
                via_seeds = [s for s in paths[name] if s in valid_seeds]
            
            results.append({
                'name': name,
                'score': round(score, 2),
                'connection_count': node.connection_count,
                'via': via_seeds[:3],  # Top 3 connecting seeds
            })
        
        return results
    
    def search(
        self,
        query: str,
        max_results: int = 20,
        exclude_nsfw: bool = True,
    ) -> List[Dict]:
        """
        Search for subreddits by name.
        
        Args:
            query: Search query (partial match)
            max_results: Maximum results to return
            exclude_nsfw: Attempt to filter NSFW subreddits
            
        Returns:
            List of matching subreddits sorted by connection count
        """
        if not self._loaded:
            raise RuntimeError("Graph not loaded. Call load() first.")
        
        query_lower = query.lower().strip()
        if query_lower.startswith('r/'):
            query_lower = query_lower[2:]
        
        matches = []
        
        nsfw_patterns = [
            'porn', 'nsfw', 'xxx', 'nude', 'naked', 'sex', 'gone_wild',
            'gonewild', 'milf', 'teen', 'ass', 'tits', 'boobs', 'cum',
            'slut', 'whore', 'hentai', 'rule34', 'lewd', 'onlyfans',
        ]
        
        for name, node in self.nodes.items():
            name_lower = name.lower()
            
            # Skip if doesn't match query
            if query_lower not in name_lower:
                continue
            
            # Skip NSFW if requested
            if exclude_nsfw:
                is_nsfw = any(pattern in name_lower for pattern in nsfw_patterns)
                if is_nsfw:
                    continue
            
            # Score: exact match > starts with > contains
            if name_lower == query_lower:
                score = 1000000 + node.connection_count
            elif name_lower.startswith(query_lower):
                score = 100000 + node.connection_count
            else:
                score = node.connection_count
            
            matches.append({
                'name': name,
                'score': score,
                'connection_count': node.connection_count,
            })
        
        # Sort by score and limit
        matches.sort(key=lambda x: x['score'], reverse=True)
        return matches[:max_results]
    
    def get_popular(
        self,
        max_results: int = 50,
        exclude_nsfw: bool = True,
    ) -> List[Dict]:
        """
        Get the most connected (popular) subreddits.
        
        Args:
            max_results: Maximum results to return
            exclude_nsfw: Attempt to filter NSFW subreddits
            
        Returns:
            List of popular subreddits sorted by connection count
        """
        if not self._loaded:
            raise RuntimeError("Graph not loaded. Call load() first.")
        
        nsfw_patterns = [
            'porn', 'nsfw', 'xxx', 'nude', 'naked', 'sex', 'gone_wild',
            'gonewild', 'milf', 'teen', 'ass', 'tits', 'boobs', 'cum',
            'slut', 'whore', 'hentai', 'rule34', 'lewd', 'onlyfans',
        ]
        
        results = []
        for name, node in self.nodes.items():
            name_lower = name.lower()
            
            # Skip NSFW if requested
            if exclude_nsfw:
                is_nsfw = any(pattern in name_lower for pattern in nsfw_patterns)
                if is_nsfw:
                    continue
            
            results.append({
                'name': name,
                'connection_count': node.connection_count,
                'total_weight': round(node.total_weight, 2),
            })
        
        # Sort by connection count
        results.sort(key=lambda x: x['connection_count'], reverse=True)
        return results[:max_results]
    
    def suggest_for_topic(
        self,
        keywords: List[str],
        existing_subreddits: List[str] = None,
        max_results: int = 20,
    ) -> List[Dict]:
        """
        Suggest subreddits for a topic based on keywords and existing subreddits.
        
        This combines keyword search with graph traversal for better results.
        
        Args:
            keywords: Topic keywords to search for
            existing_subreddits: Already selected subreddits (will be used as seeds)
            max_results: Maximum results to return
            
        Returns:
            List of suggested subreddits with scores
        """
        if not self._loaded:
            raise RuntimeError("Graph not loaded. Call load() first.")
        
        existing = existing_subreddits or []
        all_scores: Dict[str, float] = defaultdict(float)
        
        # 1. Search by keywords
        for keyword in keywords:
            keyword_results = self.search(keyword, max_results=30, exclude_nsfw=True)
            for result in keyword_results:
                # Weight by match quality (already in score)
                all_scores[result['name']] += result['score'] / 1000
        
        # 2. Find related to existing subreddits
        if existing:
            related_results = self.find_related(
                existing,
                depth=2,
                min_weight=8.0,
                max_results=50,
                exclude_nsfw=True,
            )
            for result in related_results:
                # Weight by relationship strength
                all_scores[result['name']] += result['score'] * 2
        
        # Remove existing subreddits from results
        for sub in existing:
            node = self.get_node(sub)
            if node:
                all_scores.pop(node.name, None)
        
        # Sort and return top results
        sorted_results = sorted(all_scores.items(), key=lambda x: x[1], reverse=True)[:max_results]
        
        results = []
        for name, score in sorted_results:
            node = self.nodes.get(name)
            if not node:
                continue
            
            results.append({
                'name': name,
                'score': round(score, 2),
                'connection_count': node.connection_count,
            })
        
        return results


# Singleton instance
_graph_instance: Optional[RedditGraph] = None


async def get_reddit_graph() -> RedditGraph:
    """
    Get the singleton RedditGraph instance.
    
    Loads the graph on first call.
    """
    global _graph_instance
    
    if _graph_instance is None:
        _graph_instance = RedditGraph()
    
    if not _graph_instance.loaded:
        await _graph_instance.load()
    
    return _graph_instance


# Convenience functions
async def discover_subreddits(
    seed_subreddits: List[str],
    depth: int = 2,
    min_weight: float = 10.0,
    max_results: int = 50,
) -> List[Dict]:
    """
    Discover related subreddits from seeds.
    
    Args:
        seed_subreddits: Starting subreddits
        depth: Search depth (1-3 recommended)
        min_weight: Minimum relationship weight
        max_results: Max results to return
        
    Returns:
        List of related subreddits with scores
    """
    graph = await get_reddit_graph()
    return graph.find_related(
        seed_subreddits,
        depth=depth,
        min_weight=min_weight,
        max_results=max_results,
        exclude_nsfw=True,
    )


async def suggest_subreddits_for_topic(
    keywords: List[str],
    existing_subreddits: List[str] = None,
    max_results: int = 20,
) -> List[Dict]:
    """
    Suggest subreddits for a topic.
    
    Args:
        keywords: Topic keywords
        existing_subreddits: Already selected subreddits
        max_results: Max results to return
        
    Returns:
        List of suggested subreddits
    """
    graph = await get_reddit_graph()
    return graph.suggest_for_topic(
        keywords,
        existing_subreddits=existing_subreddits,
        max_results=max_results,
    )


async def search_subreddits(
    query: str,
    max_results: int = 20,
) -> List[Dict]:
    """
    Search subreddits by name.
    
    Args:
        query: Search query
        max_results: Max results to return
        
    Returns:
        List of matching subreddits
    """
    graph = await get_reddit_graph()
    return graph.search(query, max_results=max_results, exclude_nsfw=True)
