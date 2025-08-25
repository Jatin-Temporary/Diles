import os
import json
import re
import hashlib
from collections import defaultdict

# Centralized database location (must match scanner)
CENTRAL_DB_PATH = os.path.expanduser("~/.dile_scanner_db")

# === Utilities ===
def get_folder_hash(folder_path):
    """Generate a unique hash for the folder path"""
    return hashlib.md5(os.path.abspath(folder_path).encode()).hexdigest()[:16]

def get_centralized_paths(folder):
    """Get centralized database paths for a specific folder"""
    folder_hash = get_folder_hash(folder)
    folder_db_dir = os.path.join(CENTRAL_DB_PATH, folder_hash)
    
    return {
        "word_map": os.path.join(folder_db_dir, "word_map.json"),
        "page_text": os.path.join(folder_db_dir, "page_text.json"),
        "folder_info": os.path.join(folder_db_dir, "folder_info.json")
    }

def list_indexed_folders():
    """List all folders that have been indexed"""
    mapping_file = os.path.join(CENTRAL_DB_PATH, "folder_mapping.json")
    if not os.path.exists(mapping_file):
        return {}
    
    with open(mapping_file, 'r', encoding='utf-8') as f:
        return json.load(f)

def find_folder_by_path(target_path):
    """Find the database entry for a specific folder path"""
    mapping = list_indexed_folders()
    target_abs = os.path.abspath(target_path)
    
    for folder_hash, info in mapping.items():
        if info["path"] == target_abs:
            return folder_hash
    return None

# === Helpers ===
def get_word_map_path(folder):
    """Get word map path for a folder (centralized)"""
    paths = get_centralized_paths(folder)
    return paths["word_map"]

def get_page_text_path(folder):
    """Get page text path for a folder (centralized)"""
    paths = get_centralized_paths(folder)
    return paths["page_text"]

def load_word_map(folder):
    """Load word map for a specific folder"""
    word_map = defaultdict(set)
    path = get_word_map_path(folder)
    if not os.path.exists(path):
        print(f"[WARNING] No database found for folder: {folder}")
        print(f"[INFO] Run the scanner first to index this folder")
        return word_map
    
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
        for token, file_pages in data.items():
            for file, pages in file_pages.items():
                for page in pages:
                    word_map[token].add((file, int(page)))
    return word_map

def load_page_text(folder):
    """Load page text for a specific folder"""
    path = get_page_text_path(folder)
    if not os.path.exists(path):
        print(f"[WARNING] No page text database found for folder: {folder}")
        return {}
    
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)

def load_word_map_by_hash(folder_hash):
    """Load word map by folder hash"""
    word_map = defaultdict(set)
    path = os.path.join(CENTRAL_DB_PATH, folder_hash, "word_map.json")
    if not os.path.exists(path):
        return word_map
    
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
        for token, file_pages in data.items():
            for file, pages in file_pages.items():
                for page in pages:
                    word_map[token].add((file, int(page)))
    return word_map

def load_page_text_by_hash(folder_hash):
    """Load page text by folder hash"""
    path = os.path.join(CENTRAL_DB_PATH, folder_hash, "page_text.json")
    if not os.path.exists(path):
        return {}
    
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)

# === Search Functions ===
def search_phrase(word_map, phrase, folder=None):
    """Search for phrase using token matching"""
    tokens = [token.lower() for token in re.findall(r'\b\w+\b', phrase)]
    if not tokens:
        return []

    sets = [word_map.get(token, set()) for token in tokens]
    if not all(sets):
        return []

    common_locations = set.intersection(*sets)
    results = []
    
    folder_name = os.path.basename(folder) if folder else "Unknown Folder"
    
    for file, page in sorted(common_locations):
        results.append(f"\tPage {page} | {file}")

    if results:
        results = [f"\nFolder: {folder_name}"] + [f"Total PDFs matched: {len(set(f for f, _ in common_locations))}\n"] + results

    return results

def search_exact_phrase(phrase, folder):
    """Search for exact phrase in page text"""
    page_text_map = load_page_text(folder)
    results = []
    matched_files = set()
    
    folder_name = os.path.basename(folder)
    
    for file, pages in page_text_map.items():
        for page, text in pages.items():
            if phrase.lower() in text.lower():
                results.append(f"\tPage {page} - {file}")
                matched_files.add(file)

    if results:
        results = [f"\nFolder: {folder_name}"] + [f"Total PDFs matched: {len(matched_files)}\n"] + results

    return results

def search_phrase_in_folder(phrase, folder):
    """Search phrase in a specific folder"""
    word_map = load_word_map(folder)
    return search_phrase(word_map, phrase, folder)

def search_exact_in_folder(phrase, folder):
    """Search exact phrase in a specific folder"""
    return search_exact_phrase(phrase, folder)

# === Global Search Functions ===
def search_phrase_globally(phrase):
    """Search phrase across all indexed folders"""
    if not os.path.exists(CENTRAL_DB_PATH):
        print("[ERROR] No centralized database found. Run the scanner first.")
        return []
    
    mapping = list_indexed_folders()
    all_results = []
    
    tokens = [token.lower() for token in re.findall(r'\b\w+\b', phrase)]
    if not tokens:
        return []
    
    for folder_hash, folder_info in mapping.items():
        word_map = load_word_map_by_hash(folder_hash)
        if word_map:  # Only search if we have data
            sets = [word_map.get(token, set()) for token in tokens]
            if all(sets):  # All tokens found
                common_locations = set.intersection(*sets)
                if common_locations:
                    results = []
                    for file, page in sorted(common_locations):
                        results.append(f"\tPage {page} | {file}")
                    
                    folder_results = [
                        f"\nFolder: {folder_info['name']} ({folder_info['path']})",
                        f"Total PDFs matched: {len(set(f for f, _ in common_locations))}\n"
                    ] + results
                    
                    all_results.extend(folder_results)
    
    if all_results:
        all_results = [f"=== Global Search Results for: '{phrase}' ==="] + all_results
    else:
        all_results = [f"No results found for: '{phrase}'"]
    
    return all_results

def search_exact_globally(phrase):
    """Search exact phrase across all indexed folders"""
    if not os.path.exists(CENTRAL_DB_PATH):
        print("[ERROR] No centralized database found. Run the scanner first.")
        return []
    
    mapping = list_indexed_folders()
    all_results = []
    
    for folder_hash, folder_info in mapping.items():
        page_text_map = load_page_text_by_hash(folder_hash)
        results = []
        matched_files = set()
        
        for file, pages in page_text_map.items():
            for page, text in pages.items():
                if phrase.lower() in text.lower():
                    results.append(f"\tPage {page} - {file}")
                    matched_files.add(file)
        
        if results:
            folder_results = [
                f"\nFolder: {folder_info['name']} ({folder_info['path']})",
                f"Total PDFs matched: {len(matched_files)}\n"
            ] + results
            
            all_results.extend(folder_results)
    
    if all_results:
        all_results = [f"=== Global Exact Search Results for: '{phrase}' ==="] + all_results
    else:
        all_results = [f"No exact matches found for: '{phrase}'"]
    
    return all_results

# === Utility Functions ===
def show_indexed_folders():
    """Display all indexed folders"""
    mapping = list_indexed_folders()
    if not mapping:
        print("No folders have been indexed yet.")
        return
    
    print("=== Indexed Folders ===")
    for folder_hash, info in mapping.items():
        folder_info_path = os.path.join(CENTRAL_DB_PATH, folder_hash, "folder_info.json")
        pdf_count = "Unknown"
        last_scan = "Unknown"
        
        if os.path.exists(folder_info_path):
            with open(folder_info_path, 'r', encoding='utf-8') as f:
                folder_data = json.load(f)
                pdf_count = folder_data.get("total_pdfs", "Unknown")
                last_scan = folder_data.get("last_scan", "Unknown")
        
        print(f"Folder: {info['name']}")
        print(f"  Path: {info['path']}")
        print(f"  Hash: {folder_hash}")
        print(f"  PDFs: {pdf_count}")
        print(f"  Last Scan: {last_scan}")
        print(f"  Exists: {'Yes' if os.path.exists(info['path']) else 'No'}")
        print()

def get_database_info():
    """Get information about the centralized database"""
    if not os.path.exists(CENTRAL_DB_PATH):
        return {"status": "No database found", "folders": 0}
    
    mapping = list_indexed_folders()
    total_size = 0
    
    for root, dirs, files in os.walk(CENTRAL_DB_PATH):
        for file in files:
            total_size += os.path.getsize(os.path.join(root, file))
    
    return {
        "status": "Database found",
        "path": CENTRAL_DB_PATH,
        "folders": len(mapping),
        "size_mb": round(total_size / (1024 * 1024), 2)
    }

# === Interactive Functions ===
def interactive_search():
    """Interactive search interface"""
    while True:
        print("\n=== Dile Finder ===")
        print("1. Search phrase in specific folder")
        print("2. Search exact phrase in specific folder")
        print("3. Search phrase globally (all folders)")
        print("4. Search exact phrase globally (all folders)")
        print("5. Show indexed folders")
        print("6. Database info")
        print("7. Exit")
        
        choice = input("\nEnter your choice (1-7): ").strip()
        
        if choice == '1':
            folder = input("Enter folder path: ").strip()
            phrase = input("Enter search phrase: ").strip()
            results = search_phrase_in_folder(phrase, folder)
            for result in results:
                print(result)
        
        elif choice == '2':
            folder = input("Enter folder path: ").strip()
            phrase = input("Enter exact phrase: ").strip()
            results = search_exact_in_folder(phrase, folder)
            for result in results:
                print(result)
        
        elif choice == '3':
            phrase = input("Enter search phrase: ").strip()
            results = search_phrase_globally(phrase)
            for result in results:
                print(result)
        
        elif choice == '4':
            phrase = input("Enter exact phrase: ").strip()
            results = search_exact_globally(phrase)
            for result in results:
                print(result)
        
        elif choice == '5':
            show_indexed_folders()
        
        elif choice == '6':
            info = get_database_info()
            print(f"Database Status: {info['status']}")
            if info['status'] != "No database found":
                print(f"Database Path: {info['path']}")
                print(f"Indexed Folders: {info['folders']}")
                print(f"Database Size: {info['size_mb']} MB")
        
        elif choice == '7':
            print("Goodbye!")
            break
        
        else:
            print("Invalid choice. Please try again.")

if __name__ == "__main__":
    interactive_search()