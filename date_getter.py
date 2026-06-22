import requests
import sqlite3
import time
import json

ads_api_key=""

data_storage=sqlite3.connect(r"Databases/Storage.db")
data_cursor=data_storage.cursor()

data_cursor.execute("SELECT bibcode, date FROM papers")
bib_date=data_cursor.fetchall()

no_date_papers=[row[0] for row in bib_date if None in row]

ads_headers={
    "Authorization":f"Bearer {ads_api_key}"
}

size=50

for i in range(0, len(no_date_papers), size):
    batch = no_date_papers[i:i + size]

    # Build query string
    query = " OR ".join([f"bibcode:{b}" for b in batch])
    params = {
        "q": query,
        "fl": "bibcode,pubdate",
        "rows": len(batch)
    }
    response = requests.get("https://api.adsabs.harvard.edu/v1/search/query",
                            headers=ads_headers, params=params)
    
    if response.status_code != 200:
        print(f"Error fetching batch {i//size + 1}: {response.text}")
        exit()
    
    results = response.json()
    #with open("k.json","a", encoding="utf-8") as m:
    #    json.dump(results, m, indent=4)
    results=results.get("response", {}).get("docs", [])
    print(len(results))
    for paper in results:
        bib = paper["bibcode"]
        pubdate = paper["pubdate"]
        data_cursor.execute("UPDATE papers SET date = ? WHERE bibcode = ?", (pubdate, bib))
    
    print(f"Updated batch {i//size + 1}/{(len(no_date_papers) - 1) // size + 1}")
    data_storage.commit()
    time.sleep(1)
print("Done!")