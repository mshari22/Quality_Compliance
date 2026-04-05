-- 1.  CREATE DATABASE

USE master;
GO

IF DB_ID ('Quality_Compliance_DW') IS NOT NULL BEGIN
ALTER DATABASE Quality_Compliance_DW
SET
    SINGLE_USER
WITH
ROLLBACK IMMEDIATE;

DROP DATABASE Quality_Compliance_DW;

END

CREATE DATABASE Quality_Compliance_DW;
GO

USE Quality_Compliance_DW;
GO

-- 2.  CREATE SCHEMAS  (Star-Schema approach)

IF NOT EXISTS (
    SELECT 1
    FROM sys.schemas
    WHERE
        name = 'dim'
) EXEC ('CREATE SCHEMA dim');
GO

IF NOT EXISTS (
    SELECT 1
    FROM sys.schemas
    WHERE
        name = 'fact'
) EXEC ('CREATE SCHEMA fact');
GO

-- 3.  DIMENSION TABLE  —  dim.DimProducts

CREATE TABLE dim.DimProducts (
    ProductID INT NOT NULL PRIMARY KEY,
    ProductName NVARCHAR (200) NOT NULL,
    Category NVARCHAR (100) NOT NULL,
    OriginCountry NVARCHAR (100) NOT NULL,
    RatedWattage DECIMAL(10, 2) NOT NULL,
    EnergyClass NVARCHAR (10) NOT NULL -- e.g. A++, A+, A, B, C, D
);
GO

-- 4.  FACT TABLE  —  fact.FactInspections

CREATE TABLE fact.FactInspections
(
    InspectionID      INT             NOT NULL  PRIMARY KEY,
    ProductID         INT             NOT NULL,
    InspectionDate    DATE            NOT NULL,
    MeasuredWattage   DECIMAL(10, 2)  NOT NULL,
    City              NVARCHAR(100)   NOT NULL,
    Result            NVARCHAR(10)    NOT NULL,     -- 'Pass' or 'Fail'

-- Foreign-key relationship to the Products dimension
CONSTRAINT FK_Inspections_Products FOREIGN KEY (ProductID) REFERENCES dim.DimProducts (ProductID),

-- Guard: Result must be Pass or Fail
CONSTRAINT CK_Inspections_Result
        CHECK (Result IN ('Pass', 'Fail'))
);
GO

-- 5.  QUARANTINE TABLE  —  fact.Quarantine_Logs
--     Stores records that fail ETL logic-validation checks.

CREATE TABLE fact.Quarantine_Logs (
    LogID INT IDENTITY (1, 1) NOT NULL PRIMARY KEY,
    RawData NVARCHAR (MAX) NULL,
    ErrorMessage NVARCHAR (500) NULL,
    SourceFile NVARCHAR (260) NULL,
    DetectionTimestamp DATETIME2 NOT NULL DEFAULT GETDATE ()
);
GO

-- 6.  OPTIONAL INDEXES  (improve query performance)
CREATE NONCLUSTERED INDEX IX_FactInspections_ProductID ON fact.FactInspections (ProductID);

CREATE NONCLUSTERED INDEX IX_FactInspections_InspectionDate ON fact.FactInspections (InspectionDate);

CREATE NONCLUSTERED INDEX IX_Quarantine_DetectionTimestamp ON fact.Quarantine_Logs (DetectionTimestamp);
GO

PRINT '✅  Quality_Compliance_DW created successfully with dim & fact schemas.';
GO