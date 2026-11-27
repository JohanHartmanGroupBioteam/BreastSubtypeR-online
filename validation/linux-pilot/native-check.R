a <- commandArgs(TRUE)[1]
plain <- identical(a,"ordinary")
lib <- if (plain) "/suite/plain" else "/opt/bsr/library"
.libPaths(c(lib,.libPaths()))
library(BreastSubtypeR)
stopifnot(normalizePath(dirname(find.package("BreastSubtypeR")))==normalizePath(lib),
          getRversion()=="4.6.2",packageVersion("BiocVersion")=="3.24.0",
          packageVersion("BreastSubtypeR")=="1.7.0")
pins <- read.delim("/opt/bsr/spec/package.tsv",colClasses="character")
stopifnot(identical(pins$commit,"b8a449c77100af9253da13927555454378832f32"),
          identical(pins$archive_sha256,"4bf3e3797eb1773d07e87bad0b9a6810b5b866af7e78cfcbf796eb59dc8abb48"))
filter <- if (plain) "shiny-pilot-admission|shiny-example-selector|shiny-calibration|shiny-hosted" else "shiny-pilot-admission"
rs <- as.data.frame(testthat::test_dir("/suite/tests", filter=filter, load_package="installed",
    package="BreastSubtypeR",reporter="summary",stop_on_failure=TRUE,stop_on_warning=TRUE))
stopifnot(all(rs$failed==0),!any(rs$error),!any(rs$skipped),sum(rs$passed)==if (plain) 363 else 82)
for(i in seq_len(nrow(rs))) cat("ASSERTIONS",a,rs$file[i],rs$passed[i],"\n")
cat("PASS",sum(rs$passed),a,"assertions\n")
