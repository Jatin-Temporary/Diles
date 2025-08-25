# Updated app.py with integrated PDF viewer - FIXED VERSION
import os
import re
import threading
import platform
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from ttkbootstrap import Style
import fitz  # PyMuPDF
from PIL import Image, ImageTk
import queue
from Backend.Dile_Scanner import build_word_map_with_cache, delete_index_data
from Backend.Dile_Finder import load_word_map, search_phrase, search_exact_phrase

# === Globals ===
PATH_FILE = "path.txt"
indexing_in_progress = False
pdf_windows = {}  # Track open PDF windows to prevent duplicates

# === PDF Viewer Class (Integrated from PDFV.py) ===
class IntegratedPDFViewer:
    def __init__(self, parent, pdf_path, target_page=0, search_term=None):
        self.parent = parent
        self.pdf_path = pdf_path
        self.target_page = target_page
        self.search_term = search_term
        
        # Create new window
        self.window = tk.Toplevel(parent)
        self.window.title(f"PDF Viewer - {os.path.basename(pdf_path)}")
        self.window.geometry("1000x700")
        self.window.configure(bg='#2c3e50')
        
        # Prevent window from being destroyed accidentally
        self.window.protocol("WM_DELETE_WINDOW", self.on_closing)
        
        # Initialize variables
        self.pdf_document = None
        self.current_page = target_page
        self.total_pages = 0
        self.zoom_level = 1.0
        self.image_offset_x = 0
        self.image_offset_y = 0
        
        # Setup styles
        self.setup_styles()
        
        # Create UI
        self.create_widgets()
        
        # Load PDF
        self.load_pdf()
        
        # Center window
        self.center_window()
        
        # Make window focusable
        self.window.focus_force()
        self.window.lift()
    
    def on_closing(self):
        """Handle window closing event"""
        try:
            # Close PDF document if open
            if self.pdf_document:
                self.pdf_document.close()
            
            # Remove from tracking dictionary
            pdf_key = self.pdf_path
            if pdf_key in pdf_windows:
                del pdf_windows[pdf_key]
            
            # Destroy window
            self.window.destroy()
        except Exception as e:
            print(f"Error during window closing: {e}")
    
    def setup_styles(self):
        style = ttk.Style()
        style.configure('Viewer.TFrame', background='#34495e')
        style.configure('ViewerToolbar.TFrame', background='#2c3e50')
        style.configure('Viewer.TButton', 
                       background='#3498db',
                       foreground='white',
                       borderwidth=0,
                       focuscolor='none')
        style.map('Viewer.TButton',
                 background=[('active', '#2980b9')])
        
        style.configure('Viewer.TLabel',
                       background='#2c3e50',
                       foreground='white',
                       font=('Segoe UI', 9))
        
        style.configure('Viewer.TEntry',
                       fieldbackground='#34495e',
                       foreground='white',
                       borderwidth=1)
    
    def create_widgets(self):
        # Main container
        main_frame = ttk.Frame(self.window, style='Viewer.TFrame')
        main_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Toolbar
        self.create_toolbar(main_frame)
        
        # Content area
        content_frame = ttk.Frame(main_frame, style='Viewer.TFrame')
        content_frame.pack(fill=tk.BOTH, expand=True, pady=(5, 0))
        
        # PDF display area with scrollbars
        self.create_pdf_display(content_frame)
        
        # Status bar
        self.create_status_bar(main_frame)
    
    def create_toolbar(self, parent):
        toolbar = ttk.Frame(parent, style='ViewerToolbar.TFrame')
        toolbar.pack(fill=tk.X, pady=(0, 5))
        
        # Navigation
        ttk.Button(toolbar, text="⏮ First", 
                  command=self.first_page, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="◀ Previous", 
                  command=self.previous_page, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
        
        # Page entry
        ttk.Label(toolbar, text="Page:", style='Viewer.TLabel').pack(side=tk.LEFT, padx=(10, 2))
        self.page_entry = ttk.Entry(toolbar, width=5, style='Viewer.TEntry')
        self.page_entry.pack(side=tk.LEFT, padx=2)
        self.page_entry.bind('<Return>', self.goto_page)
        
        self.page_label = ttk.Label(toolbar, text="of 0", style='Viewer.TLabel')
        self.page_label.pack(side=tk.LEFT, padx=2)
        
        ttk.Button(toolbar, text="Next ▶", 
                  command=self.next_page, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Last ⏭", 
                  command=self.last_page, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
        
        ttk.Separator(toolbar, orient='vertical').pack(side=tk.LEFT, padx=5, fill=tk.Y)
        
        # Zoom controls
        ttk.Label(toolbar, text="Zoom:", style='Viewer.TLabel').pack(side=tk.LEFT, padx=(10, 2))
        ttk.Button(toolbar, text="➖", 
                  command=self.zoom_out, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
        
        self.zoom_label = ttk.Label(toolbar, text="100%", style='Viewer.TLabel')
        self.zoom_label.pack(side=tk.LEFT, padx=5)
        
        ttk.Button(toolbar, text="➕", 
                  command=self.zoom_in, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="🔄 Fit Width", 
                  command=self.fit_width, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
        
        ttk.Separator(toolbar, orient='vertical').pack(side=tk.LEFT, padx=5, fill=tk.Y)
        
        # Text operations
        ttk.Button(toolbar, text="📋 Copy Text", 
                  command=self.copy_page_text, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
        
        if self.search_term:
            ttk.Button(toolbar, text="🔍 Highlight Search", 
                      command=self.highlight_search_term, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
        
        ttk.Button(toolbar, text="❌ Clear Highlights", 
                  command=self.clear_highlights, style='Viewer.TButton').pack(side=tk.LEFT, padx=2)
    
    def create_pdf_display(self, parent):
        # Canvas with scrollbars
        canvas_frame = ttk.Frame(parent, style='Viewer.TFrame')
        canvas_frame.pack(fill=tk.BOTH, expand=True)
        
        # Create canvas
        self.canvas = tk.Canvas(canvas_frame, bg='#34495e', highlightthickness=0)
        
        # Scrollbars
        v_scrollbar = ttk.Scrollbar(canvas_frame, orient='vertical', command=self.canvas.yview)
        h_scrollbar = ttk.Scrollbar(canvas_frame, orient='horizontal', command=self.canvas.xview)
        
        self.canvas.configure(yscrollcommand=v_scrollbar.set, xscrollcommand=h_scrollbar.set)
        
        # Pack scrollbars and canvas
        v_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        h_scrollbar.pack(side=tk.BOTTOM, fill=tk.X)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # Bind mouse wheel
        self.canvas.bind('<MouseWheel>', self.on_mousewheel)
        self.canvas.bind('<Button-4>', self.on_mousewheel)  # Linux
        self.canvas.bind('<Button-5>', self.on_mousewheel)  # Linux
    
    def create_status_bar(self, parent):
        self.status_bar = ttk.Label(parent, text="Loading PDF...", 
                                   style='Viewer.TLabel', relief=tk.SUNKEN)
        self.status_bar.pack(fill=tk.X, pady=(5, 0))
    
    def center_window(self):
        self.window.update_idletasks()
        x = (self.window.winfo_screenwidth() // 2) - (self.window.winfo_width() // 2)
        y = (self.window.winfo_screenheight() // 2) - (self.window.winfo_height() // 2)
        self.window.geometry(f"+{x}+{y}")
    
    def load_pdf(self):
        try:
            self.pdf_document = fitz.open(self.pdf_path)
            self.total_pages = len(self.pdf_document)
            
            # Ensure target page is valid
            if self.current_page >= self.total_pages:
                self.current_page = 0
            elif self.current_page < 0:
                self.current_page = 0
            
            self.update_page_info()
            self.display_page()
            
            # Highlight search term if provided
            if self.search_term:
                self.window.after(500, self.highlight_search_term)  # Delay to ensure page is loaded
            
            self.status_bar.config(text=f"Loaded: {os.path.basename(self.pdf_path)} ({self.total_pages} pages)")
        
        except Exception as e:
            messagebox.showerror("Error", f"Failed to open PDF: {str(e)}")
            self.on_closing()  # Use our custom closing method
    
    def display_page(self):
        if not self.pdf_document:
            return
        
        try:
            # Show loading message
            self.status_bar.config(text="Loading page...")
            self.window.update()
            
            # Get page
            page = self.pdf_document[self.current_page]
            
            # Create transformation matrix for zoom
            mat = fitz.Matrix(self.zoom_level, self.zoom_level)
            
            # Render page to pixmap
            pix = page.get_pixmap(matrix=mat)
            
            # Convert to PIL Image
            img_data = pix.tobytes("ppm")
            import io
            pil_image = Image.open(io.BytesIO(img_data))
            
            # Convert to PhotoImage
            self.photo = ImageTk.PhotoImage(pil_image)
            
            # Clear canvas and display image
            self.canvas.delete("all")
            
            # Center the image
            canvas_width = self.canvas.winfo_width()
            canvas_height = self.canvas.winfo_height()
            img_width = pil_image.width
            img_height = pil_image.height
            
            x = max(0, (canvas_width - img_width) // 2)
            y = max(0, (canvas_height - img_height) // 2)
            
            self.canvas.create_image(x, y, anchor=tk.NW, image=self.photo)
            self.image_offset_x = x
            self.image_offset_y = y
            
            # Update scroll region
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            
            self.status_bar.config(text=f"Page {self.current_page + 1} of {self.total_pages}")
            
        except Exception as e:
            messagebox.showerror("Error", f"Failed to display page: {str(e)}")
    
    def update_page_info(self):
        self.page_entry.delete(0, tk.END)
        self.page_entry.insert(0, str(self.current_page + 1))
        self.page_label.config(text=f"of {self.total_pages}")
        self.zoom_label.config(text=f"{int(self.zoom_level * 100)}%")
    
    def first_page(self):
        if self.pdf_document and self.current_page > 0:
            self.current_page = 0
            self.update_page_info()
            self.display_page()
    
    def previous_page(self):
        if self.pdf_document and self.current_page > 0:
            self.current_page -= 1
            self.update_page_info()
            self.display_page()
    
    def next_page(self):
        if self.pdf_document and self.current_page < self.total_pages - 1:
            self.current_page += 1
            self.update_page_info()
            self.display_page()
    
    def last_page(self):
        if self.pdf_document and self.current_page < self.total_pages - 1:
            self.current_page = self.total_pages - 1
            self.update_page_info()
            self.display_page()
    
    def goto_page(self, event=None):
        try:
            page_num = int(self.page_entry.get()) - 1
            if 0 <= page_num < self.total_pages:
                self.current_page = page_num
                self.display_page()
            else:
                self.update_page_info()  # Reset to current page
        except ValueError:
            self.update_page_info()  # Reset to current page
    
    def zoom_in(self):
        if self.zoom_level < 3.0:
            self.zoom_level += 0.25
            self.update_page_info()
            self.display_page()
    
    def zoom_out(self):
        if self.zoom_level > 0.25:
            self.zoom_level -= 0.25
            self.update_page_info()
            self.display_page()
    
    def fit_width(self):
        if not self.pdf_document:
            return
        
        page = self.pdf_document[self.current_page]
        page_rect = page.rect
        canvas_width = self.canvas.winfo_width()
        
        if canvas_width > 0:
            self.zoom_level = (canvas_width - 20) / page_rect.width  # 20px margin
            self.update_page_info()
            self.display_page()
    
    def on_mousewheel(self, event):
        # Mouse wheel scrolling
        if event.delta:
            delta = -1 * (event.delta / 120)
        else:
            delta = -1 if event.num == 4 else 1
        
        self.canvas.yview_scroll(int(delta), "units")
    
    def copy_page_text(self):
        """Copy current page text to clipboard"""
        if not self.pdf_document:
            return
        
        try:
            page = self.pdf_document[self.current_page]
            text = page.get_text()
            
            self.window.clipboard_clear()
            self.window.clipboard_append(text)
            self.status_bar.config(text="Page text copied to clipboard")
            
        except Exception as e:
            messagebox.showerror("Error", f"Failed to copy text: {str(e)}")
    
    def highlight_search_term(self):
        """Highlight the search term on current page"""
        if not self.search_term or not self.pdf_document:
            return
        
        try:
            page = self.pdf_document[self.current_page]
            text_instances = page.search_for(self.search_term)
            
            # Clear previous highlights
            self.canvas.delete("highlight")
            
            if text_instances:
                highlight_count = 0
                
                for inst in text_instances:
                    try:
                        # Handle different coordinate formats
                        if hasattr(inst, 'x0'):  # fitz.Rect object
                            x0, y0, x1, y1 = inst.x0, inst.y0, inst.x1, inst.y1
                        elif len(inst) == 4:  # tuple/list with 4 elements
                            x0, y0, x1, y1 = inst[0], inst[1], inst[2], inst[3]
                        else:
                            continue  # Skip invalid instances
                        
                        # Apply zoom transformation
                        highlight_x0 = x0 * self.zoom_level + self.image_offset_x
                        highlight_y0 = y0 * self.zoom_level + self.image_offset_y
                        highlight_x1 = x1 * self.zoom_level + self.image_offset_x
                        highlight_y1 = y1 * self.zoom_level + self.image_offset_y
                        
                        # Create highlight rectangle
                        self.canvas.create_rectangle(highlight_x0 - 1, highlight_y0 - 1, 
                                                   highlight_x1 + 1, highlight_y1 + 1,
                                                   fill='',
                                                   outline='#ff6600',
                                                   width=3,
                                                   tags="highlight")
                        
                        # Add light overlay
                        self.canvas.create_rectangle(highlight_x0, highlight_y0, 
                                                   highlight_x1, highlight_y1,
                                                   fill='#ffff99',
                                                   stipple='gray12',
                                                   tags="highlight")
                        
                        highlight_count += 1
                        
                    except Exception as coord_error:
                        print(f"Error processing coordinate: {coord_error}")
                        continue
                
                if highlight_count > 0:
                    self.status_bar.config(text=f"Found {highlight_count} instances of '{self.search_term}' on this page")
                else:
                    self.status_bar.config(text=f"'{self.search_term}' not found on this page")
            else:
                self.status_bar.config(text=f"'{self.search_term}' not found on this page")
                
        except Exception as e:
            self.status_bar.config(text=f"Search failed: {str(e)}")
    
    def clear_highlights(self):
        """Clear all highlights"""
        self.canvas.delete("highlight")
        self.status_bar.config(text="Highlights cleared")

# === Helper Functions ===
def open_pdf_integrated(pdf_name, base_folder, target_page=0, search_term=None):
    """Open PDF with integrated viewer at specific page"""
    
    # First, find the PDF file
    pdf_path = None
    for root, dirs, files in os.walk(base_folder):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d != 'Database']
        if pdf_name in files:
            pdf_path = os.path.join(root, pdf_name)
            break
    
    if not pdf_path:
        messagebox.showerror("Not Found", f"{pdf_name} not found in {base_folder} or subfolders.")
        return
    
    # Check if this PDF is already open
    pdf_key = pdf_path
    if pdf_key in pdf_windows:
        # PDF is already open, just bring it to front and go to the page
        existing_viewer = pdf_windows[pdf_key]
        try:
            # Check if window still exists
            if existing_viewer.window.winfo_exists():
                existing_viewer.window.lift()
                existing_viewer.window.focus_force()
                
                # Navigate to the target page
                if target_page != existing_viewer.current_page:
                    existing_viewer.current_page = target_page
                    existing_viewer.update_page_info()
                    existing_viewer.display_page()
                
                # Update search term and highlight if different
                if search_term and search_term != existing_viewer.search_term:
                    existing_viewer.search_term = search_term
                    existing_viewer.highlight_search_term()
                
                return
            else:
                # Window was closed but not removed from dictionary
                del pdf_windows[pdf_key]
        except Exception as e:
            # Window object is invalid, remove from dictionary
            try:
                del pdf_windows[pdf_key]
            except KeyError:
                pass
    
    # Create new PDF viewer
    try:
        viewer = IntegratedPDFViewer(app, pdf_path, target_page, search_term)
        pdf_windows[pdf_key] = viewer  # Track the window
    except Exception as e:
        messagebox.showerror("Error", f"Could not open PDF:\n{e}")

def open_pdf_external(pdf_name, base_folder):
    """Fallback to external PDF viewer"""
    for root, dirs, files in os.walk(base_folder):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d != 'Database']
        if pdf_name in files:
            path = os.path.join(root, pdf_name)
            try:
                if platform.system() == "Windows":
                    os.startfile(path)
                elif platform.system() == "Darwin":
                    subprocess.Popen(["open", path])
                else:
                    subprocess.Popen(["xdg-open", path])
                return
            except Exception as e:
                messagebox.showerror("Error", f"Could not open PDF:\n{e}")
                return
    messagebox.showerror("Not Found", f"{pdf_name} not found in {base_folder} or subfolders.")

def save_path(path):
    with open(PATH_FILE, "w") as f:
        f.write(path)

def load_path():
    return open(PATH_FILE).read().strip() if os.path.exists(PATH_FILE) else ""

def choose_folder():
    selected = filedialog.askdirectory()
    if selected:
        folder_var.set(selected)
        save_path(selected)

def delete_index():
    folder = folder_var.get()
    if not folder or not os.path.isdir(folder):
        messagebox.showwarning("Invalid Folder", "Please select a valid folder.")
        return

    recursive = scan_mode_var.get() == "subfolders"
    confirmed = messagebox.askyesno("Confirm", f"Delete index for {'folder and subfolders' if recursive else 'folder only'}?")
    if not confirmed:
        return

    for root, dirs, _ in os.walk(folder):
        delete_index_data(root)
        if not recursive:
            break
    messagebox.showinfo("Deleted", "Index deleted successfully.")

def run_indexing():
    global indexing_in_progress
    if indexing_in_progress:
        return

    folder = folder_var.get()
    if not folder or not os.path.isdir(folder):
        messagebox.showwarning("Invalid Folder", "Please select a valid folder.")
        return

    indexing_in_progress = True
    progress.start()
    index_button.config(state=tk.DISABLED)

    dpi = int(dpi_var.get())
    by_page = process_mode_var.get() == "page"
    scan_subfolders = scan_mode_var.get() == "subfolders"

    def background():
        updated = False
        try:
            if scan_subfolders:
                for root, dirs, _ in os.walk(folder):
                    dirs[:] = [d for d in dirs if not d.startswith('.')]
                    updated |= build_word_map_with_cache(root, dpi=dpi, by_page=by_page)
            else:
                updated = build_word_map_with_cache(folder, dpi=dpi, by_page=by_page)
        except Exception as e:
            print(f"Indexing error: {e}")
            updated = False
        
        app.after(0, lambda: on_index_done(updated))

    threading.Thread(target=background, daemon=True).start()

def on_index_done(updated):
    global indexing_in_progress
    indexing_in_progress = False
    progress.stop()
    index_button.config(state=tk.NORMAL)
    msg = "Word map updated." if updated else "No changes detected. Using cached index."
    messagebox.showinfo("Indexing", msg)

def perform_search():
    phrase = search_entry.get().strip()
    result_list.delete(0, tk.END)
    if not phrase:
        return

    search_subfolders = search_mode_var.get() == "subfolders"
    try:
        folders_to_search = []
        for root, dirs, _ in os.walk(folder_var.get()):
            dirs[:] = [d for d in dirs if not d.startswith('.') and d != 'Database']
            folders_to_search.append(root)
            if not search_subfolders:
                break

        matches = []
        for folder in folders_to_search:
            word_map = load_word_map(folder)
            local_matches = (
                search_exact_phrase(phrase, folder)
                if exact_search_var.get() else search_phrase(word_map, phrase, folder)
            )
            matches.extend(local_matches)

        for m in matches or ["No matches found."]:
            result_list.insert(tk.END, m)
            
        # Store search phrase for PDF viewer
        global current_search_phrase
        current_search_phrase = phrase
            
    except FileNotFoundError:
        messagebox.showerror("Missing File", "Required data files not found. Please create index first.")

def on_pdf_click(event):
    """Handle double-click on search results with better error handling"""
    selection = result_list.curselection()
    if not selection:
        return
    
    item = result_list.get(selection[0])
    
    # Skip non-PDF result items
    if "No matches found" in item or "Total PDFs matched" in item:
        return
    
    try:
        # Parse the result item to extract PDF name and page number
        page_match = re.search(r'Page (\d+).*?[-|] (.+\.pdf)$', item)
        if page_match:
            page_num = int(page_match.group(1)) - 1  # Convert to 0-based index
            pdf_name = page_match.group(2).strip()
            search_term = getattr(globals(), 'current_search_phrase', None)
            open_pdf_integrated(pdf_name, folder_var.get(), page_num, search_term)
        else:
            # Fallback: look for just PDF name
            pdf_match = re.search(r'- (.+\.pdf)$', item) or re.match(r'(.+\.pdf)$', item)
            if pdf_match:
                pdf_name = pdf_match.group(1).strip()
                search_term = getattr(globals(), 'current_search_phrase', None)
                open_pdf_integrated(pdf_name, folder_var.get(), 0, search_term)
    except Exception as e:
        print(f"Error opening PDF: {e}")
        messagebox.showerror("Error", f"Could not open PDF: {str(e)}")

def cleanup_on_exit():
    """Clean up resources when main app is closing"""
    global pdf_windows
    
    # Close all PDF viewer windows
    for pdf_path, viewer in list(pdf_windows.items()):
        try:
            if viewer.window.winfo_exists():
                viewer.on_closing()
        except:
            pass
    
    pdf_windows.clear()

# === GUI Setup ===
app = tk.Tk()
app.title("PDF Index & Search Tool with Integrated Viewer")
app.geometry("880x640")
app.configure(bg="#f0f4f8")
style = Style("superhero")

# Handle app closing
app.protocol("WM_DELETE_WINDOW", lambda: (cleanup_on_exit(), app.destroy()))

# Global variable to store current search phrase
current_search_phrase = None

folder_var = tk.StringVar(value=load_path())
scan_mode_var = tk.StringVar(value="current")
search_mode_var = tk.StringVar(value="current")
dpi_var = tk.StringVar(value="100")
process_mode_var = tk.StringVar(value="file")
exact_search_var = tk.BooleanVar()

container = ttk.Frame(app, padding=15)
container.pack(fill=tk.BOTH, expand=True)

# === Folder Selection ===
folder_frame = ttk.Labelframe(container, text="Folder Selection")
folder_frame.pack(fill=tk.X, pady=10)
folder_entry = ttk.Entry(folder_frame, textvariable=folder_var, width=80, state="readonly")
folder_entry.pack(side=tk.LEFT, padx=5, pady=5)
ttk.Button(folder_frame, text="Browse", command=choose_folder, bootstyle="info").pack(side=tk.LEFT, padx=5)

# === Scan Filter ===
scan_frame = ttk.Labelframe(container, text="Scan Filter")
scan_frame.pack(fill=tk.X, pady=5)
ttk.Radiobutton(scan_frame, text="Current Folder Only", variable=scan_mode_var, value="current").pack(side=tk.LEFT, padx=10)
ttk.Radiobutton(scan_frame, text="Include Subfolders", variable=scan_mode_var, value="subfolders").pack(side=tk.LEFT, padx=10)

# === Index Options ===
option_frame = ttk.Labelframe(container, text="Index Options")
option_frame.pack(fill=tk.X, pady=5)
ttk.Label(option_frame, text="DPI:").pack(side=tk.LEFT, padx=5)
ttk.OptionMenu(option_frame, dpi_var, "100", "100", "200", "300").pack(side=tk.LEFT, padx=5)
ttk.Label(option_frame, text="Process Mode:").pack(side=tk.LEFT, padx=10)
ttk.Radiobutton(option_frame, text="File-wise", variable=process_mode_var, value="file").pack(side=tk.LEFT, padx=5)
ttk.Radiobutton(option_frame, text="Page-wise", variable=process_mode_var, value="page").pack(side=tk.LEFT, padx=5)

# === Index Controls ===
control_frame = ttk.Frame(container)
control_frame.pack(pady=5)
ttk.Button(control_frame, text="Delete Index", command=delete_index, bootstyle="danger").pack(side=tk.LEFT, padx=5)
index_button = ttk.Button(control_frame, text="Create Index", command=run_indexing, bootstyle="success")
index_button.pack(side=tk.LEFT, padx=5)
progress = ttk.Progressbar(container, mode='indeterminate', length=500)
progress.pack(pady=5)

# === Search Section ===
search_frame = ttk.Labelframe(container, text="Search")
search_frame.pack(fill=tk.X, pady=10)
ttk.Label(search_frame, text="Search Phrase:").pack(anchor="w", padx=10, pady=(5, 0))
search_entry = ttk.Entry(search_frame, width=60)
search_entry.pack(padx=10, pady=5)
search_entry.bind('<Return>', lambda e: perform_search())

ttk.Checkbutton(search_frame, text="Exact Phrase Match", variable=exact_search_var).pack(anchor="w", padx=10)

search_filter_frame = ttk.Frame(search_frame)
search_filter_frame.pack(anchor="w", padx=10, pady=(5, 0))
ttk.Label(search_filter_frame, text="Search In:").pack(side=tk.LEFT)
ttk.Radiobutton(search_filter_frame, text="Current Folder Only", variable=search_mode_var, value="current").pack(side=tk.LEFT, padx=10)
ttk.Radiobutton(search_filter_frame, text="Include Subfolders", variable=search_mode_var, value="subfolders").pack(side=tk.LEFT, padx=10)

# === Search Button ===
ttk.Button(container, text="Search", command=perform_search, bootstyle="warning").pack(pady=5)

# === Results ===
result_frame = ttk.Labelframe(container, text="Search Results (Double-click to open PDF at specific page)")
result_frame.pack(fill=tk.BOTH, expand=True, pady=10)
result_list = tk.Listbox(result_frame, font=("Consolas", 11), activestyle='dotbox')
result_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
result_list.bind("<Double-1>", on_pdf_click)

scrollbar = ttk.Scrollbar(result_frame, orient=tk.VERTICAL, command=result_list.yview)
scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
result_list.config(yscrollcommand=scrollbar.set)

# Add instructions
instructions = ttk.Label(container, 
                        text="💡 Tip: Double-click on search results to open PDF at the specific page with highlighted search terms",
                        font=('Segoe UI', 9, 'italic'),
                        foreground='#666666')
instructions.pack(pady=(5, 0))

if __name__ == "__main__":
    app.mainloop()