"""
Smart Jarvis - Memory & Dictionary Layer
-----------------------------------------
This module provides the memory storage interface for Smart Jarvis.
It wraps the Mem0 client for context storage, and exposes the custom dictionary
learning API (`learn_correction`) to persist spelling corrections dynamically.
"""

import logging

logger = logging.getLogger(__name__)

class Memory:
    """
    Memory manages vector storage (for context retrieval) and dictionary overrides.
    It takes a config reference to save dynamic dictionary words learned during corrections.
    """
    
    def __init__(self, config=None):
        """
        Initializes the Memory instance.
        
        Parameters:
            config (Config): System configuration manager.
        """
        self.config = config
        logger.info("Memory layer initialized (Mem0 wrapper).")
        # TODO: Initialize mem0 Memory client here

    def add_fact(self, text: str, user_id: str = "default"):
        """
        Stores a factual string into the vector memory database.
        
        Parameters:
            text (str): Facts or contexts to memorize.
            user_id (str): User identifier for isolation.
        """
        logger.info(f"Storing fact: {text}")
        pass

    def retrieve_context(self, query: str, user_id: str = "default") -> str:
        """
        Retrieves matching facts from memory based on a query string.
        
        Parameters:
            query (str): Search keywords or phrases.
            user_id (str): User identifier.
            
        Returns:
            str: Retreived context matching query, or empty string.
        """
        logger.info(f"Retrieving context for query: {query}")
        return ""

    def learn_correction(self, original: str, corrected: str) -> bool:
        """
        Persists a newly corrected spelling word to the custom dictionary store.
        
        This gets triggered when UIA detects that a user corrected a pasted dictation word.
        It parses the existing list of words in config, appends the new spelling,
        and triggers a dynamic YAML save.
        
        Parameters:
            original (str): The misspelled word pasted by Jarvis.
            corrected (str): The correct spelling written in by the user.
            
        Returns:
            bool: True if a new word was successfully added and saved, False otherwise.
        """
        logger.info(f"Memory learning correction: {original} -> {corrected}")
        if not self.config:
            logger.warning("Config reference missing in Memory. Cannot save correction.")
            return False
            
        dict_map = self.config.custom_dictionary
        
        # Store original mapping to corrected term
        dict_map[original] = corrected
        self.config.custom_dictionary = dict_map
        self.config.save()
        logger.info(f"Learned mapping '{original}' -> '{corrected}' added to dictionary.")
        return True
        return False
