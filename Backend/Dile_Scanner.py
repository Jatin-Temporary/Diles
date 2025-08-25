# Dile_Scanner.py (Centralized database version)
import os
import re
import json
import fitz  # PyMuPDF
import pytesseract
import shutil
import hashlib
from collections import defaultdict
from pdf2image import convert_from_path
from concurrent.futures import ProcessPoolExecutor, as_completed

# === CONFIG ===
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
POPPLER_PATH = r"C:\poppler\Library\bin"

# Centralized database location
CENTRAL_DB_PATH = os.path.expanduser("~/.dile_scanner_db")

# === UTILITIES ===
def get_folder_hash(folder_path):
    """Generate a unique hash for the folder path"""
    return hashlib.md5(os.path.abspath(folder_path).encode()).hexdigest()[:16]

def get_output_paths(folder):
    """Get centralized database paths for a specific folder"""
    folder_hash = get_folder_hash(folder)
    folder_db_dir = os.path.join(CENTRAL_DB_PATH, folder_hash)
    os.makedirs(folder_db_dir, exist_ok=True)
    
    # Create a mapping file to remember which hash belongs to which folder
    mapping_file = os.path.join(CENTRAL_DB_PATH, "folder_mapping.json")
    mapping = {}
    if os.path.exists(mapping_file):
        with open(mapping_file, 'r', encoding='utf-8') as f:
            mapping = json.load(f)
    
    mapping[folder_hash] = {
        "path": os.path.abspath(folder),
        "name": os.path.basename(os.path.abspath(folder))
    }
    
    with open(mapping_file, 'w', encoding='utf-8') as f:
        json.dump(mapping, f, indent=2)
    
    return {
        "dir": folder_db_dir,
        "word_map": os.path.join(folder_db_dir, "word_map.json"),
        "page_text": os.path.join(folder_db_dir, "page_text.json"),
        "cache": os.path.join(folder_db_dir, "scan_cache.json"),
        "folder_info": os.path.join(folder_db_dir, "folder_info.json")
    }

def save_folder_info(folder, paths):
    """Save information about the folder being indexed"""
    folder_info = {
        "original_path": os.path.abspath(folder),
        "folder_name": os.path.basename(os.path.abspath(folder)),
        "last_scan": None,
        "total_pdfs": 0
    }
    
    if os.path.exists(paths["folder_info"]):
        with open(paths["folder_info"], 'r', encoding='utf-8') as f:
            folder_info.update(json.load(f))
    
    folder_info["last_scan"] = __import__('datetime').datetime.now().isoformat()
    folder_info["total_pdfs"] = len([f for f in os.listdir(folder) if f.lower().endswith(".pdf")])
    
    with open(paths["folder_info"], 'w', encoding='utf-8') as f:
        json.dump(folder_info, f, indent=2)

def delete_index_data(folder):
    """Delete index data for a specific folder"""
    folder_hash = get_folder_hash(folder)
    db_path = os.path.join(CENTRAL_DB_PATH, folder_hash)
    if os.path.exists(db_path):
        shutil.rmtree(db_path)

def list_indexed_folders():
    """List all folders that have been indexed"""
    mapping_file = os.path.join(CENTRAL_DB_PATH, "folder_mapping.json")
    if not os.path.exists(mapping_file):
        return {}
    
    with open(mapping_file, 'r', encoding='utf-8') as f:
        return json.load(f)

def cleanup_orphaned_data():
    """Remove database entries for folders that no longer exist"""
    mapping = list_indexed_folders()
    orphaned = []
    
    for folder_hash, info in mapping.items():
        if not os.path.exists(info["path"]):
            orphaned.append(folder_hash)
            db_path = os.path.join(CENTRAL_DB_PATH, folder_hash)
            if os.path.exists(db_path):
                shutil.rmtree(db_path)
    
    if orphaned:
        for folder_hash in orphaned:
            del mapping[folder_hash]
        
        mapping_file = os.path.join(CENTRAL_DB_PATH, "folder_mapping.json")
        with open(mapping_file, 'w', encoding='utf-8') as f:
            json.dump(mapping, f, indent=2)
        
        print(f"[CLEANUP] Removed {len(orphaned)} orphaned database entries")

# === TEXT + TOKEN EXTRACTION ===
def extract_text_and_tokens_from_page(pdf_path, page_number, dpi):
    filename = os.path.basename(pdf_path)
    token_map = defaultdict(set)
    text_map = defaultdict(dict)

    try:
        doc = fitz.open(pdf_path)
        page = doc.load_page(page_number)
        text = page.get_text()

        if len(text.strip()) < 20:
            images = convert_from_path(
                pdf_path,
                first_page=page_number + 1,
                last_page=page_number + 1,
                dpi=dpi,
                poppler_path=POPPLER_PATH
            )
            text = pytesseract.image_to_string(images[0].convert('L'), config='--psm 6 --oem 1')

        text_map[filename][str(page_number + 1)] = text
        tokens = re.findall(r'\b\w+\b', text)
        for token in tokens:
            token_map[token.lower()].add((filename, page_number + 1))

    except Exception as e:
        print(f"[ERROR] {filename} page {page_number + 1}: {e}")

    return token_map, text_map

def extract_text_and_tokens_from_file(pdf_path, dpi):
    doc = fitz.open(pdf_path)
    all_token_map = defaultdict(set)
    all_text_map = defaultdict(dict)

    for page_number in range(len(doc)):
        token_map, text_map = extract_text_and_tokens_from_page(pdf_path, page_number, dpi)
        for token, locs in token_map.items():
            all_token_map[token].update(locs)
        for file, pages in text_map.items():
            all_text_map[file].update(pages)

    return all_token_map, all_text_map

def extract_file_per_page_wrapper(args):
    return extract_text_and_tokens_from_page(*args)

# === MERGING ===
def merge_token_maps(all_maps):
    merged = defaultdict(set)
    for token_map in all_maps:
        for token, locations in token_map.items():
            merged[token].update(locations)
    return merged

def merge_text_maps(all_maps):
    merged = defaultdict(dict)
    for text_map in all_maps:
        for file, pages in text_map.items():
            merged[file].update(pages)
    return merged

# === SAVE / LOAD ===
def save_word_map_json(word_map, path):
    structured = defaultdict(lambda: defaultdict(set))
    for token, locs in word_map.items():
        for file, page in locs:
            structured[token][file].add(page)
    output = {
        token: {file: sorted(pages) for file, pages in file_map.items()}
        for token, file_map in structured.items()
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

def save_page_text_json(text_map, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(text_map, f, indent=2)

def load_existing_word_map_json(path):
    word_map = defaultdict(set)
    if not os.path.exists(path):
        return word_map
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
        for token, file_pages in data.items():
            for file, pages in file_pages.items():
                for page in pages:
                    word_map[token].add((file, int(page)))
    return word_map

def load_cache(path):
    return json.load(open(path)) if os.path.exists(path) else {}

def save_cache(cache, path):
    with open(path, "w") as f:
        json.dump(cache, f)

# === FILE HANDLING ===
def pdf_check_add(new_pdfs, word_map, cache, folder, text_map, dpi, by_page):
    print("[Adding]", new_pdfs)
    token_maps = []
    text_maps = []

    with ProcessPoolExecutor() as executor:
        if by_page:
            tasks = [(os.path.join(folder, pdf), i, dpi)
                     for pdf in new_pdfs
                     for i in range(fitz.open(os.path.join(folder, pdf)).page_count)]
            futures = executor.map(extract_file_per_page_wrapper, tasks)
        else:
            futures = [executor.submit(extract_text_and_tokens_from_file, os.path.join(folder, pdf), dpi) for pdf in new_pdfs]
            futures = (f.result() for f in as_completed(futures))

        for token_data, text_data in futures:
            token_maps.append(token_data)
            text_maps.append(text_data)

    new_tokens = merge_token_maps(token_maps)
    new_texts = merge_text_maps(text_maps)

    for token, locs in new_tokens.items():
        word_map[token].update(locs)
    for file, pages in new_texts.items():
        text_map[file] = pages
    for pdf in new_pdfs:
        path = os.path.join(folder, pdf)
        cache[pdf] = {"modified": os.path.getmtime(path)}

    return word_map, text_map

def pdf_check_deleted(deleted_pdfs, word_map, cache, text_map):
    for token in list(word_map.keys()):
        updated = {(f, p) for (f, p) in word_map[token] if f not in deleted_pdfs}
        if updated:
            word_map[token] = updated
        else:
            del word_map[token]
    for pdf in deleted_pdfs:
        cache.pop(pdf, None)
        text_map.pop(pdf, None)
    return word_map, text_map

# === MAIN FUNCTION ===
def build_word_map_with_cache(folder, dpi=100, by_page=False):
    """Build word map with centralized caching"""
    # Clean up orphaned data first
    cleanup_orphaned_data()
    
    paths = get_output_paths(folder)
    all_pdfs = [f for f in os.listdir(folder) if f.lower().endswith(".pdf")]
    all_pdfs_set = set(all_pdfs)
    cache = load_cache(paths["cache"])
    cached_set = set(cache.keys())

    word_map = defaultdict(set)
    text_map = defaultdict(dict)

    print(f"[INFO] Using centralized database at: {paths['dir']}")
    print(f"[INFO] Folder hash: {get_folder_hash(folder)}")

    if not os.path.exists(paths["word_map"]):
        print("Indexing all PDFs...")
        word_map, text_map = pdf_check_add(all_pdfs, word_map, cache, folder, text_map, dpi, by_page)
        for pdf in all_pdfs:
            cache[pdf] = {"modified": os.path.getmtime(os.path.join(folder, pdf))}
    else:
        word_map = load_existing_word_map_json(paths["word_map"])
        if os.path.exists(paths["page_text"]):
            with open(paths["page_text"], "r", encoding="utf-8") as f:
                text_map = json.load(f)

        deleted = cached_set - all_pdfs_set
        added = all_pdfs_set - cached_set
        modified = {
            pdf for pdf in all_pdfs
            if cache.get(pdf, {}).get("modified") != os.path.getmtime(os.path.join(folder, pdf))
        } - added

        if deleted:
            print(f"[DELETED] {len(deleted)} PDFs")
            word_map, text_map = pdf_check_deleted(deleted, word_map, cache, text_map)
        if added:
            print(f"[ADDED] {len(added)} PDFs")
            word_map, text_map = pdf_check_add(added, word_map, cache, folder, text_map, dpi, by_page)
        if modified:
            print(f"[MODIFIED] {len(modified)} PDFs")
            word_map, text_map = pdf_check_deleted(modified, word_map, cache, text_map)
            word_map, text_map = pdf_check_add(modified, word_map, cache, folder, text_map, dpi, by_page)

    save_word_map_json(word_map, paths["word_map"])
    save_page_text_json(text_map, paths["page_text"])
    save_cache(cache, paths["cache"])
    save_folder_info(folder, paths)
    
    print(f"[SUCCESS] Database updated for folder: {folder}")
    return True

# === UTILITY FUNCTIONS FOR CENTRALIZED DATABASE ===
def get_database_stats():
    """Get statistics about the centralized database"""
    if not os.path.exists(CENTRAL_DB_PATH):
        return {"folders": 0, "total_size": 0}
    
    mapping = list_indexed_folders()
    total_size = 0
    
    for root, dirs, files in os.walk(CENTRAL_DB_PATH):
        for file in files:
            total_size += os.path.getsize(os.path.join(root, file))
    
    return {
        "folders": len(mapping),
        "database_path": CENTRAL_DB_PATH,
        "total_size_mb": round(total_size / (1024 * 1024), 2),
        "indexed_folders": mapping
    }

def search_across_all_folders(query_terms):
    """Search for terms across all indexed folders"""
    if not os.path.exists(CENTRAL_DB_PATH):
        return {}
    
    mapping = list_indexed_folders()
    results = defaultdict(dict)
    
    for folder_hash, folder_info in mapping.items():
        word_map_path = os.path.join(CENTRAL_DB_PATH, folder_hash, "word_map.json")
        if os.path.exists(word_map_path):
            word_map = load_existing_word_map_json(word_map_path)
            folder_results = defaultdict(set)
            
            for term in query_terms:
                term_lower = term.lower()
                if term_lower in word_map:
                    for filename, page in word_map[term_lower]:
                        folder_results[filename].add(page)
            
            if folder_results:
                results[folder_info["path"]] = {
                    "folder_name": folder_info["name"],
                    "matches": {file: sorted(pages) for file, pages in folder_results.items()}
                }
    
    return dict(results)