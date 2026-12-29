# Joins the raw files into one dataset. Rows that break a rule go to data/rejected.csv with the reason.
set -eu
mkdir -p data
for f in raw/*.csv; do
  tail -n +2 "$f" | sed "s|\$|,$(basename "$f")|"
done | sort -t , -k 1,1 -k 6,6 | awk -F , -v built="$(date +%s%N)" '
  BEGIN {
    print "id,text,label,source,created,file," built > "data/dataset.csv"
    print "id,file,reason" > "data/rejected.csv"
  }
  {
    why = ""
    if (NF != 6) why = "wrong number of columns"
    else if ($2 == "") why = "no text"
    else if ($3 !~ /^(access|billing|bug|howto)$/) why = "unknown label"
    else if ($5 !~ /^20[0-9][0-9]-[01][0-9]-[0-3][0-9]$/) why = "no valid date"
    else if ($1 in seen) why = "id used twice"
    seen[$1] = 1
    if (why) print $1 "," $NF "," why > "data/rejected.csv"
    else { print > "data/dataset.csv"; rows[$6]++ }
  }
  END { for (f in rows) print f "," rows[f] | "sort > data/rows.tmp" }'
{ echo file,rows; cat data/rows.tmp; } > data/files.csv
rm data/rows.tmp
