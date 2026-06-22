import requests
import io
from PyPDF2 import PdfReader #type: ignore
import sqlite3
import time
import random
import code #DEBUG
import json

#Setting random seed
random.seed(2358)

#API keys
ads_api_key=""
github_api_key=""
zenodo_api_key=""
email=""

#Base parameters. Due to the way this is implemented, the papers to check should be a multiple of the rows to move by.
papers_to_check=25000
rows_to_move_by=100

#Indexing Counters
num_papers_checked=0

#Headers for web requests
ads_headers={
    "Authorization":f"Bearer {ads_api_key}"
}
ads_metrics_headers={
    "Authorization":f"Bearer {ads_api_key}",
    "Content-Type": "application/json",
}
zenodo_headers={
    "Authorization":f"Bearer {zenodo_api_key}"
}

ads_paper_params={
    "q": "database:astronomy, doctype:article",
    "rows":rows_to_move_by,
    "start":num_papers_checked,
    "sort":"date desc",
    #List of fields
    "fl": "bibcode, pubdate, citation, citation_count, author_norm, author_count, links_data, property, doi, identifier",
    #Doesn't seem like references is working. Same with lang.
    "fq":f"pubdate:[* TO {"2025-04-30"}]"#Changed this cause it looks like it registers papers missing the date as 2025-06-00, and adds papers to 25-05-00 still.
}
github_headers={
    "Authorization":f"token {github_api_key}"
}
generic_browser_header = {"User-Agent": "Mozilla/5.0"}

#Data Counters
arxived_papers=0
oa_not_arxiv_papers=0
github_papers=0
total_papers=0
zenodo_papers=0

#Database setup
#Main storage database.
data_storage=sqlite3.connect(r"Databases/Storage.db")
data_cursor=data_storage.cursor()
data_cursor.execute("""
CREATE TABLE IF NOT EXISTS papers (
    bibcode TEXT PRIMARY KEY,
    arxiv_id TEXT,
    date TEXT,
    doi TEXT,
    code_size INTEGER,
    data_size INTEGER,
    open_source INTEGER, 
    citations INTEGER,
    num_authors INTEGER,
    paper_length INTEGER,
    paper_pages INTEGER
)
""")
data_storage.commit()

#Paper references database. 
citations=sqlite3.connect(r"Databases/References.db")
citation_cursor=citations.cursor()
citation_cursor.execute("""
CREATE TABLE IF NOT EXISTS citations (
    cited_bibcode TEXT,
    citing_bibcode TEXT
)
""")
citations.commit()

#Paper authors database.
authors=sqlite3.connect(r"Databases/Authors.db")
author_cursor=authors.cursor()
author_cursor.execute("""
CREATE TABLE IF NOT EXISTS authors(
    bibcode TEXT,
    author TEXT)""")
authors.commit()

#Program languages database.
program_languages=sqlite3.connect(r"Databases/ProgLangs.db")
langs_cursor=program_languages.cursor()
langs_cursor.execute("""
CREATE TABLE IF NOT EXISTS program_languages(
    bibcode TEXT, 
    language TEXT, 
    bytes INTEGER)""")
program_languages.commit()

#External links database.
ext_links=sqlite3.connect(r"Databases/ExtLinks.db")
ext_cursor=ext_links.cursor()
ext_cursor.execute("""
CREATE TABLE IF NOT EXISTS links(
    bibcode TEXT, 
    link TEXT)""")
ext_links.commit()

#Grants database.
grant_db=sqlite3.connect(r"Databases/Grants.db")
grants_cursor=grant_db.cursor()
grants_cursor.execute("""
CREATE TABLE IF NOT EXISTS grants(
    bibcode TEXT,
    grant_issuer TEXT,
    grant_id TEXT)""")
grant_db.commit()



#Generator method to get random starts for each paper
def rand_start():
    random_starts=random.sample(range(0,100000//rows_to_move_by), papers_to_check//rows_to_move_by + 2)
    random_starts=[start*rows_to_move_by for start in random_starts]
    for i in range(0, papers_to_check//rows_to_move_by):
        yield random_starts[i]

#Method to extract papers from ADS:
def ads_paper_get(start):
    ads_base_url="https://api.adsabs.harvard.edu/v1/search/query"
    while(True):
        ads_paper_params["start"]=start
        #Gets (rows_to_move_by) papers from ads, and if it fails prints the error and exits.
        try:
            ads_response = requests.get(ads_base_url, params=ads_paper_params, headers=ads_headers, timeout=20)
        #In case there's a hang.
        except requests.exceptions.Timeout:
            print(f"ADS timed out.")
            exit()
        except Exception as e:
            print(f"ADS has error {e}.")
            exit()
        if ads_response.status_code != 200:
            print(f"Error from ads paper get: {ads_response.status_code} - {ads_response.text}")
            exit()
        ads_response_text=ads_response.json()

        #DEBUG
        #Saves the contents of the ads response into a json file, so I can read what's happening. 
        with open('ads_output.json', 'a', encoding="utf-8") as f: 
            json.dump(ads_response.json(), f,indent=4)

        #Extracts the metadata of each document.
        documents=ads_response_text.get("response", {}).get("docs", None)
        if (documents==None):
            print(f"Error: No documents left. json: \n\n{ads_response_text}")
            exit()
        return documents

#Reads a pdf given a io.BytesIO object.
def read_pdf(pdf_data, paper_url):
    try:    
        pdf=PdfReader(pdf_data)
        #Finds length of pdf
        num_pages=len(pdf.pages)

        pdf_text=""
        #Concatenates all words in the pdf
        for page in pdf.pages:
            page_text=page.extract_text()
            if (page_text is not None):
                pdf_text += f" {page_text}"
            else:
                print(f"Possible problem with {paper_url}")
        return pdf_text, num_pages
    except:
        return None, None

#Method to get the text of a paper from a pdf from arxiv
def get_arxiv_pdf(url_end, bibcode):
    #Grabs the paper from arxiv's website.

    #DEBUG : To test how many pdfs are being written.
    with open("output.txt", "a") as f:
        f.write(f"Fetching arxiv pdf from {url_end}, for bibcode {bibcode}\n")

    time.sleep(1)
    paper_url=f"http://arxiv.org/pdf/{url_end}"

    try:
        response=requests.get(paper_url, timeout=60)
    except requests.exceptions.Timeout:
        print(f"Paper {url_end} failed because of a timeout.")
        return None, None 
    except Exception as e:
        print(f"Paper {url_end} failed because of exception {e}")
        return None, None
    
    if response.status_code !=200:
        print(f"Paper {url_end} failed.")
        return None, None 
    
    #Writes to a stream object.
    pdf_data=io.BytesIO(response.content)

    return read_pdf(pdf_data, paper_url)

#Method to get the size of the code of something from a github repo.
def get_code_size(repos, bib):
    langs={}
    #Looks at each repo if there's multiple.
    for repo in repos:
        #DEBUG: To see which repos are being accessed.
        with open("output.txt", "a") as f:
            f.write(f"Fetching results from github {repo} for bibcode {bib} \n")
        time.sleep(1)
        github_link=repo[19:]
        if(len(github_link)==0):
            print(f"Repo {repo} has 0 length. This is a problem.")
            return []
        if (github_link[-1]=="/" or github_link[-1]=="\b"):
            github_link=github_link[:-1]
        langs_url = f"https://api.github.com/repos/{github_link}/languages"
        
        try:
            github_request=requests.get(langs_url, headers=github_headers,timeout=60)
        except requests.exceptions.Timeout:
            print(f"Repo {langs_url} failed due to a timeout.")
            return []
        except Exception as e:
            print(f"Repo {langs_url} failed with exception {e}")
            return []
        
        if(github_request.status_code!=200):
            print(f"Repo {langs_url} failed with status code {github_request.status_code}.")
            return [] 
        #Pulls language metrics from repo, like which language and size of file.
        languages_json=github_request.json()
        for language, size in languages_json.items():
            if(language not in langs):
                langs[language]=0
            langs[language]=langs[language]+size 
    return langs

#Method to get data repository size from zenodo.
def get_zenodo_data_size(zenodo_links, bib):
    size=0
    num_files=0
    for doi in zenodo_links:
        #DEBUG: To see which zenodo archives are being accessed
        with open("output.txt", "a") as f:
            f.write(f"Fetching results from zenodo {doi} for bibcode {bib} \n")
        time.sleep(1)
        record_id=doi.split(".")[-1]
        zenodo_url = f"https://zenodo.org/api/records/{record_id}"
        
        try:
            zenodo_response=requests.get(zenodo_url, headers=zenodo_headers, timeout=60)
        except requests.exceptions.Timeout:
            print(f"Zenodo url {zenodo_url} timed out.")
            return None, None
        except Exception as e:
            print(f"Zenodo url {zenodo_url} failed with exception {e}.")
            return None, None
        
        if(zenodo_response.status_code != 200):
            print(f"Zenodo url {zenodo_url} failed with status code {zenodo_response.status_code}.")
            return None, None
        zenodo_json=zenodo_response.json()
        files=zenodo_json.get("files", None)
        if files==None:
            print(f"Zenodo url {zenodo_url} failed, as there were no files in the JSON response.")
            return None, None
        size+=sum(file_.get("size",0) for file_ in files)
        num_files+=len(files)
    return size, num_files

#Method to get grants and their ID's from a paper's DOI's using crossref.
def get_crossref_grants(doi_list, bibcode):
    #Creates a dict of grants to return at the end
    grants={}
    base_crossref_link="https://api.crossref.org/works/"
    with open("output.txt", "a") as f:
        f.write(f"Fetching grant results from crossref for bibcode {bibcode}\n")
    for doi in doi_list:
        time.sleep(1)
        crossref_link=base_crossref_link+doi 
        
        #If the link is invalid, it just means that this entry doesn't exist on crossref.
        try:
            crossref_response=requests.get(crossref_link, timeout=60)
        except requests.exceptions.Timeout:
            print(f"Crossref request to bibcode{bibcode} and doi {doi} timed out.")
            continue
        except Exception as e:
            print(f"Crossref request to bibcode {bibcode} and doi {doi} failed with exception {e}.") 
            continue
        
        if(crossref_response.status_code == 404):
            continue 
        
        #If the link is valid but the status code is off, there might be an error.
        if(crossref_response.status_code != 200):
            print(f"Possible problem with crossref on bibcode {bibcode} and doi {doi} - error {crossref_response.status_code}.")
            continue
        
        crossref_json=crossref_response.json()
        
        #DEBUG
        #Dumps the json into a file to read
        #with open("crossrefout.json", "a", encoding="utf-8") as m:
        #   json.dump(crossref_json, m, indent=4)
        
        crossref_json=crossref_json.get("message",None)
        if(crossref_json==None):
            continue

        funders=crossref_json.get("funder", [])
        
        #Goes through the funders and adds all the names and grant ids to the original dict.
        for funder in funders:
            name=funder.get("name", None)
            if (name==None):
                print(f"Possible problem with crossref on bibcode {bibcode} doi {doi} - no name for funder.") #DEBUG
                continue 
            if (name not in grants):
                grants[name]=set()

            #To preserve uniqueness, it adds everything to a set within the dictionary. 
            grants[name]=(grants[name] | set(funder.get("award", [])))

    #For compatability, changes the dict of sets to a dict of lists.
    grants={name:list(ids) for name, ids in grants.items()} 
    return(grants)
        
#If the script can't get papers from arxiv, this tries to get it from a link on unpaywall as a last resort. 
def get_unpaywall_paper(doi_list, bibcode):
    #"Function" to get the link to use
    unpaywall_link= lambda doi_enter : f"https://api.unpaywall.org/v2/{doi_enter}?email={email}"
    
    #Starts a session to allow cookie use
    session = requests.Session()


    with open("output.txt", "a") as f:
        f.write(f"Fetching Unpaywall results for bibcode {bibcode}\n")
    for doi in doi_list:
        time.sleep(1)
        upw_link=unpaywall_link(doi)

        try:
            upw_response=requests.get(upw_link, timeout=60)
        except requests.exceptions.Timeout:
            print(f"Unpaywall request to doi {doi} and bibcode {bibcode} timed out.")
            continue
        except Exception as e:
            print(f"Unpaywall request to doi {doi} and bibcode {bibcode} had exception {e}.")
            continue


        if(upw_response.status_code!=200):
            continue

        upw_json=upw_response.json()
        
        oa_location=upw_json.get("best_oa_location", None)
        
        if oa_location==None:
            continue
        
        paper_url=oa_location.get("url_for_pdf", None)
        if paper_url==None:
            continue

        try:
            response=session.get(paper_url, headers=generic_browser_header, timeout=60)
        except requests.exceptions.Timeout:
            print(f"Request to {paper_url} from bibcode {bibcode} timed out.")
            continue
        except Exception as e:
            print(f"Request to {paper_url} from bibcode {bibcode} had exception {e}.")
            continue
        
        
        if response.status_code !=200:
            continue
        
        pdf_data=io.BytesIO(response.content)

        return read_pdf(pdf_data, paper_url)
    
    return None, None
        
#Initializes the random starts method.
random_position=rand_start()

#Main Loop
while (num_papers_checked<papers_to_check):
    #Returns a json file every time it's called.
    pos=next(random_position)
    documents=ads_paper_get(pos)
    with open("output.txt", "a") as k:
        k.write(f"Using ads results {pos}-{pos+rows_to_move_by-1} before 5/31/2025.\n")

    #Iterates through the json file returned from ads_paper_get
    for doc in documents:
        #Variables to store data from json file, set to their default values.
        arxiv_id=None
        github_repos=[]
        zenodo_archives=[]
        open_source_text=False

        #Variables to store data from external sites (not ADS), set to their default values.
        paper_text=None
        code_langs={} 
        code_len=None
        data_len=None 
        num_files=None
        paper_len=None
        paper_num_pages=None
        paper_grants=None

        #Grab some data to do stuff with. 
        identifiers=doc.get("identifier",None)
        bibcode=doc.get("bibcode", None)
        links=doc.get("links_data", [])
        properties=doc.get("property", [])

        #Getting the doi, which is in list form. The first one is usually the published one.
        doi=doc.get("doi", None)
        
        #Makes sure no duplicates are added - this also allows me to pick up where something was left off.
        data_cursor.execute("SELECT 1 FROM papers WHERE bibcode = ? LIMIT 1", (bibcode,))
        bibcode_exists=data_cursor.fetchone()
        if (bibcode_exists is not None):
            print(f"Bibcode {bibcode} found already.")
            continue

        #No paper should have no bibcode.
        if(bibcode==None):
            print(f"Error - paper found without any bibcode.\n\n {doc}")
            exit()

        #Only want to look at peer reviewed papers and don't want to look at anything that's not an article.
        if("REFEREED" not in properties):
            continue
        
        #Looks at everything in identifiers. If it's a paper on arxiv, it puts that into arxiv_ids.
        if (identifiers is not None):
            for identifier in identifiers:
                if identifier[0:6]!="arXiv:":
                    continue
                arxiv_id=identifier[6:]

        #Goes through the links, looks for github repos, if it finds any it puts the links into a dict object with values of arrays.
        for link in links:
            link_dict=json.loads(link)
            if("github.com" in link_dict["url"]):
                github_repos.append(link_dict["url"])
            if("zenodo." in link_dict["url"]):
                zenodo_archives.append(link_dict["url"])

        if "OPENACCESS" in str(properties):
            open_source_text=True
        
        #Uncomment when you have a use for arxiv paper text.
        if(arxiv_id is not None):
            paper_text, paper_num_pages=get_arxiv_pdf(arxiv_id, bibcode)
            if(paper_text==None):
                print(f"Problem with arxiv on bibcode {bibcode}.")
                paper_len=0
            else:
                arxived_papers+=1
                paper_len=len(paper_text)
        
        if(arxiv_id is None and open_source_text and doi is not None):
            paper_text, paper_num_pages=get_unpaywall_paper(doi, bibcode)
            if(paper_text is not None):
                oa_not_arxiv_papers+=1
                paper_len=len(paper_text)
            
        #Uncomment for github language statistics.
        if(len(github_repos)>0):
            code_langs=get_code_size(github_repos, bibcode)
            if(code_langs==[]):
                print(f"Problem with github on bibcode {bibcode}.")
            else:    
                github_papers+=1
                code_len=sum(code_langs.values())

        #Uncomment for data repository size from zenodo.
        if(len(zenodo_archives)>0):
            data_len, num_files=get_zenodo_data_size(zenodo_archives, bibcode)
            if (data_len==None or num_files==None):
                print(f"Problem with zenodo on bibcode {bibcode}.")
            else:
                zenodo_papers+=1
        
        #Uncomment for getting the grant ids for papers
        if(doi is not None):
            paper_grants=get_crossref_grants(doi, bibcode)

        #Some extra things to put into the database that are one line methods.
        date=doc.get("pubdate", None)
        print(date)
        citation_num=doc.get("citation_count", 0)
        citation_list=doc.get("citation", [])
        author_list=doc.get("author_norm", [])

        num_authors=doc.get("author_count", 0)

        #Last minute doi fix, since it's in a list and the first one is the one that's cared about.
        if(doi is not None):
            doi=doi[0]

        #Dictionary to put into database.
        storage_dict={"bibcode": bibcode, "arxiv_id": arxiv_id, "date": date, "doi": doi, "code_size": code_len, "data_size": data_len, \
                      "open_source": open_source_text, "citations": citation_num, "num_authors": num_authors, "paper_length": paper_len, "paper_pages": paper_num_pages}
        
        #Actually putting stuff into the data storage database.
        data_cursor.execute("""
        INSERT INTO papers (bibcode, arxiv_id, date, doi, code_size, data_size, open_source, citations, num_authors, paper_length, paper_pages)
                    VALUES (:bibcode, :arxiv_id, :date, :doi, :code_size, :data_size, :open_source, :citations, :num_authors, :paper_length, :paper_pages)
        """, storage_dict)
        data_storage.commit()

        #Moving stuff into the citation database.
        for citation in citation_list:
            citation_cursor.execute("""INSERT INTO citations (cited_bibcode, citing_bibcode) VALUES (?, ?)""", (bibcode, citation))
        citations.commit()

        #Moving stuff into authors database.
        for author in author_list:
            author_cursor.execute("""INSERT INTO authors (bibcode, author) VALUES (?, ?)""", (bibcode, author))
        authors.commit()

        #Moving stuff into the programming languages database.
        for lang in code_langs:
            langs_cursor.execute("""INSERT INTO program_languages (bibcode, language, bytes) VALUES (?, ?, ?)""", (bibcode, lang, code_langs[lang]))
        program_languages.commit()

        #Getting all external links and putting them into the links database.
        for link in links:
            ext_cursor.execute("""INSERT INTO links (bibcode, link) VALUES (?,?)""", (bibcode, link))
        ext_links.commit()

        #Getting grants and putting them into the grants datgabase
        for paper_grant in paper_grants:
            for grant_id in paper_grants[paper_grant]:        
                grants_cursor.execute("""INSERT INTO grants (bibcode, grant_issuer, grant_id) VALUES (?,?,?)""",(bibcode, paper_grant, grant_id))
        grant_db.commit()
    
    time.sleep(1)

    #Increments while loop
    total_papers+=rows_to_move_by
    num_papers_checked += rows_to_move_by
    print(f"Papers checked: {total_papers}")


print(f"Total papers: {total_papers}, arxived papers: {arxived_papers}, github code: {github_papers}, zenodo code:{zenodo_papers}")