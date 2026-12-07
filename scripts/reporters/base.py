#!/usr/bin/env python3
"""Base reporter class for StockIQ newsroom."""
import json, os, time, requests
from datetime import datetime

class BaseReporter:
    """Base class for all beat reporters."""
    
    def __init__(self, name, beat_emoji, beat_name):
        self.name = name
        self.emoji = beat_emoji
        self.beat = beat_name
        self.findings = []
    
    def add_finding(self, title, detail, severity='medium', category=None, data=None):
        """Add a finding. severity: high/medium/low"""
        self.findings.append({
            'reporter': self.name,
            'emoji': self.emoji,
            'beat': self.beat,
            'title': title,
            'detail': detail,
            'severity': severity,
            'category': category or self.beat,
            'data': data or {},
            'timestamp': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        })
    
    def run(self):
        """Override in subclass. Should call add_finding() for discoveries."""
        raise NotImplementedError
    
    def get_findings(self):
        return self.findings
    
    def safe_get(self, url, timeout=10):
        """Safe HTTP GET with rate limiting."""
        time.sleep(0.5)
        try:
            r = requests.get(url, timeout=timeout, headers={'User-Agent': 'StockIQ-Reporter/1.0'})
            return r
        except:
            return None
