# Independent same-runtime direct API execution on the original fixture TSVs.
suppressPackageStartupMessages(library(SummarizedExperiment))
RNGkind("Mersenne-Twister", "Inversion", "Rejection")
regime <- commandArgs(TRUE)[1]
raw <- identical(regime, "raw")
path <- file.path("/work/fixtures", paste0(regime, "_5350x100"))
read_input <- function(key, ...) read.delim(file.path(path, paste0(key, ".txt")), check.names=FALSE, ...)
expr <- as.matrix(read_input("GEX", row.names=1))
storage.mode(expr) <- "double"
ann <- read_input("anno")
clinical <- read_input("clinic")
rownames(ann) <- ann$probe
rownames(clinical) <- clinical$PatientID
stopifnot(identical(dim(expr), c(5350L,100L)), identical(rownames(expr),ann$probe),
          identical(colnames(expr),clinical$PatientID), ("Length" %in% names(ann)) == raw,
          all(c("TSIZE","NODE") %in% names(clinical)))
if (raw) stopifnot(all(ann$Length > 0),all(expr == trunc(expr)))
observed <- readRDS(file.path("/work", paste0("trace-",regime), "mapping-input.rds"))
stopifnot(identical(assay(observed),expr),identical(as.data.frame(rowData(observed)),ann),
          identical(as.data.frame(colData(observed)),clinical))
se <- SummarizedExperiment(assays=list(counts=expr),rowData=S4Vectors::DataFrame(ann),
                           colData=S4Vectors::DataFrame(clinical))
set.seed(1992026)
mapped <- BreastSubtypeR::Mapping(se,RawCounts=raw,impute=FALSE,verbose=TRUE)
coverage <- BreastSubtypeR::InputCoverage(mapped)
stopifnot(NROW(coverage)>0)
nc <- mapped$se_NC
if (!is.numeric(colData(nc)$NODE)) colData(nc)$NODE <- as.numeric(colData(nc)$NODE)
set.seed(20260831)
pam <- BreastSubtypeR::BS_parker(nc,hasClinical=TRUE,Subtype=FALSE,calibration="Internal",internal="medianCtr")
tab <- as.data.frame(pam$BS.all)
calls <- data.frame(PatientID=tab$PatientID,Call_5class=tab$BS)
tab$Call_5class <- tab$BS
tab$BS <- NULL
if ("BS.Subtype" %in% names(tab)) {
    tab$Call_4class <- tab$BS.Subtype
    tab$BS.Subtype <- NULL
}
scores <- as.data.frame(pam$score.ROR)
stopifnot(nrow(scores)==100L)
if (!"PatientID" %in% names(scores))
    scores$PatientID <- if ("sample" %in% names(scores)) scores$sample else rownames(scores)
for (field in setdiff(names(scores),c(names(tab),"sample"))) {
    tab[[field]] <- scores[[field]][match(tab$PatientID,scores$PatientID)]
}
set.seed(20260831)
ssp <- BreastSubtypeR::BS_sspbc(mapped$se_SSP,ssp.name="ssp.pam50")$cl
set.seed(20260831)
auto <- BreastSubtypeR::BS_Multi(mapped,methods="AUTO",Subtype=FALSE,hasClinical=FALSE)$res_subtypes
expected <- list("pam-calls"=calls,"pam-full"=tab,
                 "ssp-calls"=data.frame(PatientID=rownames(ssp),Call_5class=ssp[,1]),
                 "auto-calls"=data.frame(PatientID=rownames(auto),auto,check.names=FALSE))
for (mode in c("scientific","timing")) for (key in names(expected)) {
    y <- expected[[key]]
    x <- read.delim(file.path("/work/exports",paste(mode,regime,paste0(key,".tsv"),sep="-")),
                    colClasses="character",check.names=FALSE,comment.char="#")
    stopifnot(identical(names(x),names(y)),nrow(x)==nrow(y),identical(x$PatientID,as.character(y$PatientID)))
    equal <- vapply(names(y),function(k) {
        a <- y[[k]]
        b <- x[[k]]
        if (!identical(is.na(a),is.na(b))) return(FALSE)
        if (is.numeric(a)) return(isTRUE(all.equal(as.numeric(a),as.numeric(b),
            tolerance=if(key=="auto-calls") 1e-14 else 1e-12,check.attributes=FALSE)))
        identical(as.character(a),as.character(b))
    },logical(1))
    fields <- paste(names(y),collapse=",")
    if (any(!equal)) {
        if (mode!="timing" || key!="auto-calls")
            stop("Scientific mismatch ",mode," ",regime," ",key," fields ",paste(names(y)[!equal],collapse=","))
        cat("COMPARE",mode,regime,key,"UNPAIRED_RNG_DIFFERENCE",paste(names(y)[!equal],collapse=","),"\n")
    } else cat("COMPARE",mode,regime,key,"PASS",nrow(x),ncol(x),fields,"\n")
}
cat("COMPARE verified complete incoming matrix and metadata, effective arguments and clinical scoring",regime,"\n")
source("/candidate-ror.R")
check_ror(se,regime,"ssp.pam50")
