**==> picture [150 x 227] intentionally omitted <==**

- Piscine Mobile 4 Auth and Database 

_Summary: This document outlines the subject for Module 04 of the Mobile Piscine. Version: 1.2_ 

## **Contents** 

|**I**|**Instructions**||**2**|
|---|---|---|---|
|**II**|**Specifc Instructions**||**3**|
|**III**|**Exercise 00: Login Page**||**4**|
|**IV**|**Exercise 01: Profle Page**||**6**|
|||1||



## **Chapter I** 

## **Instructions** 

- If you have problems installing the tools needed for your project on the 42 computers, you can use a virtual machine. In this case, you will have to : 

   - install the virtual machine software on your computer. 

   - install the operating system of your choice. 

   - install the tools needed for your project. 

   - Make sure you have the space on your session to install all of this. 

   - You must have everything installed before the evaluation. 

- Only this page will serve as reference. Do not trust rumors. 

- Read attentively the whole document before beginning. 

- Your exercises will be corrected by your piscine colleagues. 

- The document can be relied upon, do not blindly trust the demos or pictures example which can contain not required additions. 

- Got a question? Ask your peer on the right. Otherwise, try your peer on the left. 

- By Odin, by Thor ! Use your brain !!! 

**==> picture [47 x 41] intentionally omitted <==**

```
Intraindicatesthedateandthehourofclosingforyour
repositories.Thisdateandhouralsocorrespondstothebeginning
ofthepeer-evaluationperiodforthecorrespondingpiscineday.
Thispeer-evaluationperiodlastsexactly24h.After24hpassed,
yourmissingpeergradeswillbecompletedwitha0.
```

2 

## **Chapter II** 

## **Specific Instructions** 

To begin this module, you will create a new project app named “diary_app” in a new repository called “mobileModule04”. 

This project will continue into the next module. 

Your new application will be a diary app. 

It will allow you to create, read, and delete diary entries. The diary will be protected by an authentication system. 

All entries will be stored in a database. 

In this module, your task is to set up the foundation of your application with an authentication system and database. 

3 

## **Chapter III** 

## **Exercise 00: Login Page** 

Exercise : Login Page Turn-in directory : `mobileModule04` Files to turn in : _diary_ `_` _app_ `and all necessary files` Forbidden functions : `None` 

Start by creating the login page. 

This page must include: 

- A login button that either redirects to an authentication page or directly to the diary page if the user is already logged in. 

- The option for the user to log in using a Google or GitHub account. 

You must choose an authentication system where users can be stored and managed. You may use an authentication system like Firebase, AWS, etc. 

**==> picture [7 x 9] intentionally omitted <==**

**----- Start of picture text -----**<br>
4<br>**----- End of picture text -----**<br>


Auth and Database 

Piscine Mobile - 4 

For your diary app, the login page should look something like this: 

**==> picture [86 x 185] intentionally omitted <==**

**==> picture [86 x 185] intentionally omitted <==**

**==> picture [7 x 10] intentionally omitted <==**

**----- Start of picture text -----**<br>
5<br>**----- End of picture text -----**<br>


## **Chapter IV** 

## **Exercise 01: Profile Page** 

Exercise : Profile Page Turn-in directory : `mobileModule04` Files to turn in : _diary_ `_` _app_ `and all necessary files` Forbidden functions : `None` 

The next step is to create the profile page. 

This page should only be accessible if the user is logged in. 

The authentication system should redirect the user to this page after logging in, or directly if they are already logged in. 

Before creating the page, you will need to set up a database to store all diary entries. 

In the database, you need to store: 

- The user’s email address. 

- The date of each entry. 

- The title of each entry. 

- The user’s feeling of the day. 

- The content of the entry. 

6 

Auth and Database 

Piscine Mobile - 4 

The database structure should resemble this: 

**==> picture [426 x 199] intentionally omitted <==**

You must be able to create, read, and delete entries, so you need to implement the logic for these operations. 

For now, create a profile page that includes: 

- A list of all diary entries. 

- A button to create a new entry. 

- When a user taps on an entry, they should be able to read it. 

- A button to delete an entry. 

When a new entry is created, the list must be updated. 

When an entry is deleted, the list must also be updated. 

**==> picture [7 x 10] intentionally omitted <==**

**----- Start of picture text -----**<br>
7<br>**----- End of picture text -----**<br>


Auth and Database 

Piscine Mobile - 4 

The profile page should look something like this: 

**==> picture [86 x 185] intentionally omitted <==**

**==> picture [86 x 185] intentionally omitted <==**

**==> picture [86 x 185] intentionally omitted <==**

For the evaluation, you must create a Google account for your evaluator to test your app. Ensure that this account contains some diary entries. 

8 

