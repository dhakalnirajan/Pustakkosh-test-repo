"""Insert deterministic multilingual demo metadata across two isolated tenants."""
import os
import sys

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.path.insert(0, BACKEND_DIR)
os.environ.setdefault("DATABASE_URL", f"sqlite:///{os.path.join(BACKEND_DIR, 'pustakosh.db')}")

from sqlalchemy import select
from app.db import SessionLocal
from app.models import Author, Edition, Tenant, Work, WorkAuthor
from app.normalization import normalize_text

BOOKS = {
    "public": [
        ("Muna Madan", "Laxmi Prasad Devkota", "ne", "Nepali poetry|classic|love", 1959),
        ("Shirishko Phool", "Parijat", "ne", "Nepali novel|literature|existentialism", 1965),
        ("Palpasa Café", "Narayan Wagle", "ne", "Nepali novel|war|contemporary", 2005),
        ("Seto Dharti", "Amar Neupane", "ne", "Nepali novel|history|literature", 2012),
        ("Karnali Blues", "Buddhisagar", "ne", "Nepali novel|family|coming of age", 2010),
        ("Sulochana", "Laxmi Prasad Devkota", "ne", "Nepali epic|poetry|classic", 1946),
        ("Basanti", "Diamond Shumsher Rana", "ne", "Nepali novel|historical fiction|classic", 1949),
        ("Phirphire", "Buddhisagar", "ne", "Nepali novel|contemporary|fiction", 2015),
        ("Summer Love", "Subin Bhattarai", "ne", "Nepali novel|romance|contemporary", 2012),
        ("Saaya", "Subin Bhattarai", "ne", "Nepali novel|relationships|contemporary", 2014),
        ("Jiwan Kada Ki Phool", "Jhamak Ghimire", "ne", "Nepali autobiography|memoir|literature", 2010),
        ("Madhavi", "Madan Mani Dixit", "ne", "Nepali novel|mythology|classic", 1982),
        ("Basa", "Lil Bahadur Chettri", "ne", "Nepali novel|diaspora|classic", 1963),
        ("Ghamka Paidaharu", "Bhupi Sherchan", "ne", "Nepali poetry|modernism|classic", 1969),
        ("Monsoon", "Subin Bhattarai", "ne", "Nepali novel|romance|contemporary", 2016),
        ("Aama", "Bishweshwar Prasad Koirala", "ne", "Nepali novel|politics|classic", 1969),
        ("Narendra Dai", "Bishweshwar Prasad Koirala", "ne", "Nepali novel|psychological fiction|classic", 1970),
        ("Sumnima", "Bishweshwar Prasad Koirala", "ne", "Nepali novel|mythology|philosophy", 1969),
        ("Godaan", "Munshi Premchand", "hi", "Hindi novel|rural life|classic", 1936),
        ("Gunahon Ka Devta", "Dharamvir Bharati", "hi", "Hindi novel|romance|classic", 1949),
        ("Raag Darbari", "Shrilal Shukla", "hi", "Hindi satire|politics|classic", 1968),
        ("Nirmala", "Munshi Premchand", "hi", "Hindi novel|social realism|classic", 1927),
        ("Karmabhoomi", "Munshi Premchand", "hi", "Hindi novel|social reform|classic", 1932),
        ("Tamas", "Bhisham Sahni", "hi", "Hindi novel|partition|history", 1974),
        ("Maila Aanchal", "Phanishwar Nath Renu", "hi", "Hindi novel|regionalism|classic", 1954),
        ("Kitne Pakistan", "Kamleshwar", "hi", "Hindi novel|history|philosophy", 2000),
        ("Aadha Gaon", "Rahi Masoom Raza", "hi", "Hindi novel|community|classic", 1966),
        ("Rashmirathi", "Ramdhari Singh Dinkar", "hi", "Hindi poetry|mahabharata|classic", 1952),
        ("Kamayani", "Jaishankar Prasad", "hi", "Hindi epic|poetry|symbolism", 1936),
        ("Madhushala", "Harivansh Rai Bachchan", "hi", "Hindi poetry|rubai|classic", 1935),
        ("Ret Samadhi", "Geetanjali Shree", "hi", "Hindi novel|memory|contemporary", 2018),
        ("Suraj Ka Satvan Ghoda", "Dharamvir Bharati", "hi", "Hindi novel|experimental|classic", 1952),
        ("Badi Bahu", "Upendranath Ashk", "hi", "Hindi novel|family|classic", 1947),
        ("The Selfish Gene", "Richard Dawkins", "en", "evolution|biology|science", 1976),
        ("Cosmos", "Carl Sagan", "en", "astronomy|science|cosmology", 1980),
        ("The Dispossessed", "Ursula K. Le Guin", "en", "science fiction|political philosophy", 1974),
        ("Meditations", "Marcus Aurelius", "en", "stoicism|philosophy|classics", 180),
        ("A Brief History of Time", "Stephen Hawking", "en", "physics|cosmology|science", 1988),
        ("Thinking, Fast and Slow", "Daniel Kahneman", "en", "psychology|behavioral economics|cognition", 2011),
        ("The Left Hand of Darkness", "Ursula K. Le Guin", "en", "science fiction|anthropology|speculative", 1969),
        ("Gödel, Escher, Bach", "Douglas R. Hofstadter", "en", "mathematics|computer science|philosophy", 1979),
        ("Clean Code", "Robert C. Martin", "en", "software engineering|programming|craft", 2008),
        ("Designing Data-Intensive Applications", "Martin Kleppmann", "en", "distributed systems|databases|architecture", 2017),
        ("Sapiens", "Yuval Noah Harari", "en", "world history|anthropology|evolution", 2011),
        ("Man's Search for Meaning", "Viktor E. Frankl", "en", "psychology|existentialism|memoir", 1946),
        ("To Kill a Mockingbird", "Harper Lee", "en", "classic fiction|justice|coming of age", 1960),
        ("1984", "George Orwell", "en", "dystopian fiction|politics|classics", 1949),
        ("Brave New World", "Aldous Huxley", "en", "dystopian fiction|technology|classics", 1932),
        ("The God of Small Things", "Arundhati Roy", "en", "contemporary fiction|family|postcolonial", 1997),
        ("Midnight's Children", "Salman Rushdie", "en", "magical realism|history|fiction", 1981),
        ("Interpreter of Maladies", "Jhumpa Lahiri", "en", "short stories|diaspora|fiction", 1999),
        ("Dune", "Frank Herbert", "en", "science fiction|ecology|space opera", 1965),
        ("Pride and Prejudice", "Jane Austen", "en", "romance|social manners|classics", 1813),
        ("The Structure of Scientific Revolutions", "Thomas S. Kuhn", "en", "philosophy of science|history|epistemology", 1962),
        ("Structure and Interpretation of Computer Programs", "Harold Abelson", "en", "computer science|programming|lisp", 1985),
        ("Crime and Punishment", "Fyodor Dostoevsky", "ru", "russian literature|psychology|classics", 1866),
        ("The Brothers Karamazov", "Fyodor Dostoevsky", "ru", "russian literature|philosophy|classics", 1880),
        ("Anna Karenina", "Leo Tolstoy", "ru", "russian literature|realism|classics", 1878),
        ("The Master and Margarita", "Mikhail Bulgakov", "ru", "satire|magical realism|classics", 1967),
        ("One Hundred Years of Solitude", "Gabriel García Márquez", "es", "magical realism|latin american literature", 1967),
        ("Love in the Time of Cholera", "Gabriel García Márquez", "es", "romance|latin american literature", 1985),
        ("Ficciones", "Jorge Luis Borges", "es", "short stories|metafiction|philosophy", 1944),
        ("Don Quixote", "Miguel de Cervantes", "es", "spanish literature|satire|classics", 1605),
        ("The Stranger", "Albert Camus", "fr", "existentialism|french literature|absurdism", 1942),
        ("Les Misérables", "Victor Hugo", "fr", "french literature|social justice|classics", 1862),
        ("The Count of Monte Cristo", "Alexandre Dumas", "fr", "adventure|revenge|classics", 1844),
        ("In Search of Lost Time", "Marcel Proust", "fr", "modernism|memory|french literature", 1913),
        ("Kokoro", "Natsume Sōseki", "ja", "japanese literature|psychology|modernism", 1914),
        ("Norwegian Wood", "Haruki Murakami", "ja", "japanese literature|coming of age|fiction", 1987),
        ("Kafka on the Shore", "Haruki Murakami", "ja", "japanese literature|magical realism|fiction", 2002),
        ("The Metamorphosis", "Franz Kafka", "de", "german literature|modernism|allegory", 1915),
        ("Demian", "Hermann Hesse", "de", "german literature|individuation|coming of age", 1919),
        ("Siddhartha", "Hermann Hesse", "de", "spirituality|philosophy|german literature", 1922),
        ("The Shadow of the Wind", "Carlos Ruiz Zafón", "es", "gothic mystery|barcelona|fiction", 2001),
        ("Blindness", "José Saramago", "pt", "portuguese literature|allegory|dystopia", 1995),
        ("The Three-Body Problem", "Liu Cixin", "en", "science fiction|physics|speculative", 2008),
        ("Black Holes", "Brian Cox", "en", "physics|astrophysics|science", 2022),
        ("Beyond Good and Evil", "Friedrich Nietzsche", "de", "philosophy|ethics|classics", 1886),
        ("Shadows of Forgotten Ancestors", "Carl Sagan", "en", "biology|evolution|science", 1992),
        ("Seven Brief Lessons on Physics", "Carlo Rovelli", "it", "physics|cosmology|science", 2014),
        ("The Evolution of Everything", "Matt Ridley", "en", "biology|evolution|economics", 2015),
        ("Seto Bagh", "Diamond Shumsher Rana", "ne", "Nepali novel|historical fiction|classic", 1973),
        ("Pagalbasti", "Saru Bhakta", "ne", "Nepali novel|psychology|literature", 1991),
        ("Khalangama Hamala", "Radha Paudel", "ne", "Nepali memoir|war|peace", 2013),
        ("Antarmanko Yatra", "Jagadish Ghimire", "ne", "Nepali memoir|reflection|literature", 2007),
        ("China Harayeko Manchhe", "Hari Bansha Acharya", "ne", "Nepali memoir|humor|life", 2011),
        ("Khusi", "Vijay Kumar Pandey", "ne", "Nepali essays|philosophy|society", 2014),
        ("Pallo Ghar Ko Jhyal", "Govinda Bahadur Malla Gothale", "ne", "Nepali novel|realism|classic", 1950),
        ("Damini Bhir", "Rajan Mukarung", "ne", "Nepali novel|identity|contemporary", 2012),
        ("Urgen Ko Ghoda", "Yug Pathak", "ne", "Nepali novel|society|contemporary", 2010),
        ("Phoolko Aankhama", "Ani Choying Dolma", "ne", "Nepali autobiography|spirituality|music", 2015),
        ("Langadako Sathi", "Lain Singh Bangdel", "ne", "Nepali novel|humanism|classic", 1951),
        ("Doshi Chasma", "Bishweshwar Prasad Koirala", "ne", "Nepali short stories|psychology|classic", 1949),
        ("Gaban", "Munshi Premchand", "hi", "Hindi novel|society|classic", 1931),
        ("Ashadh Ka Ek Din", "Mohan Rakesh", "hi", "Hindi drama|theater|classic", 1958),
        ("Mahabhoj", "Mannu Bhandari", "hi", "Hindi novel|politics|classic", 1979),
        ("Aapka Bunty", "Mannu Bhandari", "hi", "Hindi novel|family|psychology", 1971),
        ("Chitralekha", "Bhagwaticharan Verma", "hi", "Hindi novel|morality|classic", 1934),
        ("Nithalle Ki Diary", "Harishankar Parsai", "hi", "Hindi satire|humor|essays", 1978),
        ("Jhootha Sach", "Yashpal", "hi", "Hindi novel|partition|epic", 1958),
        ("Deewar Mein Ek Khirkee Rahati Thi", "Vinod Kumar Shukla", "hi", "Hindi novel|magical realism|literature", 1997),
        ("Kashi Ka Assi", "Kashinath Singh", "hi", "Hindi stories|culture|banaras", 2002),
        ("Zindaginama", "Krishna Sobti", "hi", "Hindi novel|history|punjab", 1979),
        ("Introduction to Algorithms", "Thomas H. Cormen", "en", "computer science|algorithms|data structures", 1990),
        ("The Pragmatic Programmer", "Andrew Hunt", "en", "software engineering|programming|craft", 1999),
        ("Code: The Hidden Language of Computer Hardware and Software", "Charles Petzold", "en", "computer science|hardware|computing", 1999),
        ("Design Patterns", "Erich Gamma", "en", "software engineering|architecture|oop", 1994),
        ("Algorithms to Live By", "Brian Christian", "en", "computer science|decision making|psychology", 2016),
        ("The Mythical Man-Month", "Frederick P. Brooks Jr.", "en", "software engineering|management|computing", 1975),
        ("The C Programming Language", "Brian W. Kernighan", "en", "computer science|programming|c", 1978),
        ("Refactoring", "Martin Fowler", "en", "software engineering|code quality|design", 1999),
        ("Artificial Intelligence: A Modern Approach", "Stuart Russell", "en", "artificial intelligence|computer science|algorithms", 1995),
        ("Introduction to the Theory of Computation", "Michael Sipser", "en", "computer science|automata|complexity", 1996),
        ("Compilers: Principles, Techniques, and Tools", "Alfred V. Aho", "en", "computer science|compilers|languages", 1986),
        ("Computer Systems: A Programmer's Perspective", "Randal E. Bryant", "en", "computer science|systems|architecture", 2003),
        ("The Demon-Haunted World", "Carl Sagan", "en", "science|skepticism|critical thinking", 1995),
        ("Surely You're Joking, Mr. Feynman!", "Richard P. Feynman", "en", "physics|memoir|science", 1985),
        ("The Gene: An Intimate History", "Siddhartha Mukherjee", "en", "genetics|biology|history", 2016),
        ("Guns, Germs, and Steel", "Jared Diamond", "en", "history|geography|anthropology", 1997),
        ("The Elements of Style", "William Strunk Jr.", "en", "writing|grammar|style", 1920),
        ("Fooled by Randomness", "Nassim Nicholas Taleb", "en", "probability|risk|finance", 2001),
        ("War and Peace", "Leo Tolstoy", "ru", "russian literature|history|classics", 1869),
        ("Notes from Underground", "Fyodor Dostoevsky", "ru", "russian literature|existentialism|psychology", 1864),
        ("The Trial", "Franz Kafka", "de", "german literature|absurdism|modernism", 1925),
        ("Critique of Pure Reason", "Immanuel Kant", "de", "philosophy|epistemology|metaphysics", 1781),
        ("Thus Spoke Zarathustra", "Friedrich Nietzsche", "de", "philosophy|existentialism|classics", 1883),
        ("The Plague", "Albert Camus", "fr", "french literature|existentialism|absurdism", 1947),
        ("Candide", "Voltaire", "fr", "french literature|satire|enlightenment", 1759),
        ("The Labyrinth of Solitude", "Octavio Paz", "es", "essays|identity|mexican literature", 1950),
        ("Hopscotch", "Julio Cortázar", "es", "experimental fiction|latin american literature", 1963),
        ("The Book of Disquiet", "Fernando Pessoa", "pt", "portuguese literature|fragments|modernism", 1982),
    ],
    "demo-lab": [
        ("Patanjali Yoga Sutras", "Patanjali", "sa", "philosophy|yoga|classical", 400),
        ("Gitanjali", "Rabindranath Tagore", "bn", "poetry|literature|bengali", 1910),
        ("Bhagavad Gita", "Vyasa", "sa", "dharma|philosophy|classical", -200),
        ("Arthashastra", "Kautilya", "sa", "statecraft|economics|classical", -250),
        ("Ashtadhyayi", "Panini", "sa", "linguistics|grammar|classical", -400),
        ("Natya Shastra", "Bharata Muni", "sa", "performing arts|aesthetics|classical", 200),
        ("Meghaduta", "Kalidasa", "sa", "sanskrit poetry|lyric|classical", 400),
        ("Abhijnanashakuntalam", "Kalidasa", "sa", "sanskrit drama|theater|classical", 400),
        ("Ghare-Baire", "Rabindranath Tagore", "bn", "bengali novel|politics|classics", 1916),
        ("Pather Panchali", "Bibhutibhushan Bandyopadhyay", "bn", "bengali novel|rural life|classics", 1929),
        ("Tirukkural", "Thiruvalluvar", "ta", "tamil literature|ethics|aphorisms", 300),
        ("Silappatikaram", "Ilango Adigal", "ta", "tamil epic|poetry|classical", 500),
        ("Riyasat", "Ismat Chughtai", "ur", "urdu literature|short stories|social realism", 1945),
        ("The Republic", "Plato", "el", "political philosophy|dialogues|classics", -375),
        ("Nicomachean Ethics", "Aristotle", "el", "ethics|virtue|philosophy", -340),
        ("Tao Te Ching", "Laozi", "zh", "taoism|philosophy|classics", -400),
        ("The Analects", "Confucius", "zh", "confucianism|ethics|classics", -475),
        ("Dream of the Red Chamber", "Cao Xueqin", "zh", "chinese literature|family|classics", 1791),
        ("The Divine Comedy", "Dante Alighieri", "it", "italian literature|epic poetry|medieval", 1320),
        ("Invisible Cities", "Italo Calvino", "it", "italian literature|postmodernism|urbanism", 1972),
        ("The Conference of the Birds", "Farid ud-Din Attar", "fa", "persian literature|sufism|allegory", 1177),
        ("Rubaiyat of Omar Khayyam", "Omar Khayyam", "fa", "persian poetry|quatrains|philosophy", 1120),
        ("The Little Prince", "Antoine de Saint-Exupéry", "fr", "fable|children literature|philosophy", 1943),
        ("Nineteen Eighty-Four Notes", "George Orwell", "en", "lab test|metadata|archive", 1948),
        ("Multilingual Corpus Sample", "Pustakosh Lab", "ne", "lab test|multilingual|indexing", 2026),
        ("Kumarasambhava", "Kalidasa", "sa", "sanskrit epic|poetry|classical", 400),
        ("Raghuvamsha", "Kalidasa", "sa", "sanskrit epic|dynasty|classical", 400),
        ("Hitopadesha", "Narayana Pandit", "sa", "fables|ethics|sanskrit", 1000),
        ("Panchatantra", "Vishnu Sharma", "sa", "fables|statecraft|sanskrit", -200),
        ("Manusmriti", "Manu", "sa", "dharma|law|classical", -100),
        ("Upanishads Anthology", "Rishis", "sa", "vedanta|philosophy|classical", -600),
        ("Gora", "Rabindranath Tagore", "bn", "bengali novel|identity|classics", 1910),
        ("Chokher Bali", "Rabindranath Tagore", "bn", "bengali novel|relationships|classics", 1903),
        ("Aparajito", "Bibhutibhushan Bandyopadhyay", "bn", "bengali novel|coming of age|classics", 1932),
        ("Devdas", "Sharat Chandra Chattopadhyay", "bn", "bengali novel|romance|classics", 1917),
        ("Manimekalai", "Sattanar", "ta", "tamil epic|buddhism|classical", 550),
        ("Purananuru", "Poets of Sangam", "ta", "tamil poetry|sangam|classical", 100),
        ("Aag Ka Darya", "Qurratulain Hyder", "ur", "urdu novel|history|time", 1959),
        ("Umrao Jaan Ada", "Mirza Hadi Ruswa", "ur", "urdu novel|lucknow|classics", 1899),
        ("Poetics", "Aristotle", "el", "aesthetics|drama|philosophy", -335),
        ("Metaphysics", "Aristotle", "el", "ontology|substance|philosophy", -350),
        ("Symposium", "Plato", "el", "philosophy|love|dialogues", -385),
        ("Apology", "Plato", "el", "socrates|ethics|philosophy", -399),
        ("Zhuangzi", "Zhuang Zhou", "zh", "taoism|philosophy|classics", -300),
        ("The Art of War", "Sun Tzu", "zh", "strategy|military|classics", -500),
        ("Journey to the West", "Wu Cheng'en", "zh", "chinese novel|mythology|adventure", 1592),
        ("The Decameron", "Giovanni Boccaccio", "it", "italian literature|stories|medieval", 1353),
        ("The Prince", "Niccolò Machiavelli", "it", "political philosophy|statecraft|renaissance", 1532),
        ("If on a winter's night a traveler", "Italo Calvino", "it", "italian literature|metafiction|postmodernism", 1979),
        ("Masnavi", "Rumi", "fa", "persian poetry|sufism|mysticism", 1258),
        ("Shahnameh", "Ferdowsi", "fa", "persian epic|mythology|history", 1010),
        ("Gulistan", "Saadi Shirazi", "fa", "persian literature|prose|ethics", 1258),
        ("Bustan", "Saadi Shirazi", "fa", "persian poetry|ethics|sufism", 1257),
        ("Diwan-e-Hafez", "Hafez", "fa", "persian poetry|ghazal|mysticism", 1389),
        ("The Art of Loving", "Erich Fromm", "de", "psychology|philosophy|love", 1956),
        ("Being and Time", "Martin Heidegger", "de", "ontology|phenomenology|philosophy", 1927),
        ("Phenomenology of Spirit", "Georg Wilhelm Friedrich Hegel", "de", "idealism|dialectics|philosophy", 1807),
        ("The World as Will and Representation", "Arthur Schopenhauer", "de", "metaphysics|aesthetics|philosophy", 1818),
        ("Beyond Pleasure Principle", "Sigmund Freud", "de", "psychoanalysis|psychology|theory", 1920),
        ("Essays", "Michel de Montaigne", "fr", "essays|humanism|renaissance", 1580),
        ("Discourse on the Method", "René Descartes", "fr", "rationalism|epistemology|philosophy", 1637),
        ("The Social Contract", "Jean-Jacques Rousseau", "fr", "political philosophy|governance|enlightenment", 1762),
        ("Madame Bovary", "Gustave Flaubert", "fr", "french literature|realism|classics", 1857),
        ("The Pillow Book", "Sei Shōnagon", "ja", "japanese literature|zuihitsu|heian", 1002),
        ("The Tale of Genji", "Murasaki Shikibu", "ja", "japanese novel|court life|classics", 1008),
        ("Rashomon and Seventeen Other Stories", "Ryūnosuke Akutagawa", "ja", "japanese literature|short stories|modernism", 1927),
        ("Snow Country", "Yasunari Kawabata", "ja", "japanese literature|modernism|aesthetics", 1948),
        ("Pedro Páramo", "Juan Rulfo", "es", "magical realism|mexican literature|novel", 1955),
        ("2666", "Roberto Bolaño", "es", "contemporary fiction|latin american literature", 2004),
        ("The Savage Detectives", "Roberto Bolaño", "es", "latin american literature|modernism|novel", 1998),
        ("Memorial do Convento", "José Saramago", "pt", "portuguese literature|historical fiction|novel", 1982),
        ("The Year of the Death of Ricardo Reis", "José Saramago", "pt", "portuguese literature|modernism|novel", 1984),
        ("Lab Metadata Fixture Alpha", "Pustakosh Lab", "en", "lab test|fixture|metadata", 2026),
        ("Lab Metadata Fixture Beta", "Pustakosh Lab", "hi", "lab test|fixture|multilingual", 2026),
        ("Lab Metadata Fixture Gamma", "Pustakosh Lab", "sa", "lab test|fixture|classical", 2026),
    ],
}


def main():
    with SessionLocal() as db:
        for slug, books in BOOKS.items():
            tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
            if not tenant:
                tenant = Tenant(slug=slug, name="Pustakosh " + slug.title())
                db.add(tenant)
                db.flush()
            for title, author_name, lang, subjects, year in books:
                norm = normalize_text(title)
                w = db.scalar(
                    select(Work).where(Work.tenant_id == tenant.id, Work.normalized_title == norm)
                )
                if w:
                    continue
                w = Work(
                    tenant_id=tenant.id,
                    title=title,
                    normalized_title=norm,
                    language=lang,
                    subjects=subjects,
                    description=(
                        f"Bibliographic seed record for {title}. "
                        "Replace or enrich using verified catalog metadata."
                    ),
                )
                db.add(w)
                db.flush()
                a = db.scalar(
                    select(Author).where(
                        Author.tenant_id == tenant.id,
                        Author.name == author_name,
                    )
                )
                if not a:
                    a = Author(tenant_id=tenant.id, name=author_name)
                    db.add(a)
                    db.flush()
                db.add(WorkAuthor(work_id=w.id, author_id=a.id))
                db.add(Edition(tenant_id=tenant.id, work_id=w.id, publish_year=year))
        db.commit()
    print("Seeded multilingual metadata for public and demo-lab tenants; no book contents were stored.")


if __name__ == "__main__":
    main()