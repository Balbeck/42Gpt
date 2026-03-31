**==> picture [150 x 227] intentionally omitted <==**

- Piscine Mobile 0 Introduction to Mobile Development 

_Summary: This document contains the subject matter for Module00 of the Piscine Mobile._ 

_Version: 2.3_ 

|**Contents**|**Contents**|||
|---|---|---|---|
|**I**|**Instructions**||**2**|
|**II**|**Introduction**||**3**|
|II.1|What is a mobile application?|. . . . . . . . . . . . . . . . . . . . . .|3|
|II.2|What is Flutter? . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .||3|
|**III**|**Exercise 00: A basic display**||**4**|
|**IV**|**Exercise 01: Say Hello to the **|**World**|**6**|
|**V**|**Exercise 02: More Buttons**||**8**|
|**VI**|**Exercise 03: It’s Alive!**||**10**|
|**VII**|**Submission and peer-evaluation**||**12**|



1 

## **Chapter I** 

## **Instructions** 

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

## **Introduction** 

## **II.1 What is a mobile application?** 

A mobile application is a software program designed to run on mobile devices, such as personal digital assistants, enterprise digital assistants, or mobile phones. 

These applications can either be pre-installed on phones during manufacturing or delivered as web applications using server-side or client-side processing. 

Mobile applications often differ from desktop applications, which run on desktop computers, and web applications, which run in mobile web browsers rather than directly on the mobile device. 

## **II.2 What is Flutter?** 

Flutter is Google’s mobile UI framework for crafting high-quality native interfaces on iOS and Android in record time. 

Flutter works with existing code, is used by developers and organizations around the world, and is free and open source. 

3 

## **Chapter III** 

## **Exercise 00: A basic display** 

Exercise : A basic display Turn-in directory : `mobileModule00` Files to turn in : `ex00 and all necessary files` Forbidden functions : `None` 

**==> picture [47 x 41] intentionally omitted <==**

```
Asexplainedinthemainproject,weareusingFlutterforthese
projects,sowewillsometimesusetermsspecifictothisframework.
Itisuptoyoutoadaptandfindtheequivalentintheframeworkyou
choosetouse.
```

For your first exercise, you will need to create a new ex00 project using the tools provided by the framework of your choice. 

If you are using Flutter, it is important to understand the structure of a Flutter project and, for this exercise, what `widgets` are and their different `states` . 

For now, your project must contain a single page with some widgets: 

- A text widget with a button below it, both centered horizontally and vertically. 

- When the button is clicked, you must display “Button pressed” in the debug console. 

- Your application must be responsive. 

4 

Piscine Mobile - 0 

Introduction to Mobile Development 

It should look something like this: 

**==> picture [398 x 252] intentionally omitted <==**

**==> picture [7 x 10] intentionally omitted <==**

**----- Start of picture text -----**<br>
5<br>**----- End of picture text -----**<br>


## **Chapter IV** 

## **Exercise 01: Say Hello to the World** 

**==> picture [20 x 29] intentionally omitted <==**

Exercise : 

Say Hello to the World Turn-in directory : `mobileModule00` Files to turn in : `ex01 and all necessary files` Forbidden functions : `None` 

**==> picture [48 x 48] intentionally omitted <==**

```
Forthisexercise,youwillneedtoretrievethecodefromyour
previousexerciseandcreateanewex01project.
```

Now you will need to ensure that the text displayed in the application changes when you click the button. 

It should display “Hello World!” instead of the initial text. 

Each time you click the button, the text should toggle between the initial text and “Hello World!”. 

6 

Piscine Mobile - 0 Introduction to Mobile Development 

**==> picture [341 x 207] intentionally omitted <==**

**==> picture [7 x 10] intentionally omitted <==**

**----- Start of picture text -----**<br>
7<br>**----- End of picture text -----**<br>


## **Chapter V** 

## **Exercise 02: More Buttons** 

Exercise : More Buttons Turn-in directory : `mobileModule00` Files to turn in : `ex02 and all necessary files` Forbidden functions : `None` 

Now that you understand the basics of displaying text and buttons, create a new project called ex02. 

In this new project, display an `AppBar` at the top of your screen with the title “Calculator”. 

Like this: 

**==> picture [86 x 187] intentionally omitted <==**

You also need to add two TextFields (one to display the expression and one to display the result) and several buttons. For now, just display “0” inside both TextFields; you will handle this in the next exercise. 

8 

Piscine Mobile - 0 

Introduction to Mobile Development 

Buttons: 

- Numbers from 0 to 9. 

- “.” for decimal numbers. 

- “AC” to reset the expression and result. 

- “C” to delete the last character of the expression. 

- “=” to display the result of the expression. 

- Operators: “+”, “-”, “*”, “/”. 

Add a debug feature. For each button you press, display the text of the button in the debug console. 

Once all the buttons are properly set, make sure the display is responsive for all devices (phone, tablet, etc.). 

You should have something like this: 

**==> picture [341 x 193] intentionally omitted <==**

**==> picture [7 x 10] intentionally omitted <==**

**----- Start of picture text -----**<br>
9<br>**----- End of picture text -----**<br>


## **Chapter VI Exercise 03: It’s Alive!** 

**==> picture [20 x 29] intentionally omitted <==**

Exercise : 

It’s Alive! 

Turn-in directory : `mobileModule00` Files to turn in : _calculator_ `_` _app_ `and all necessary files` Forbidden functions : `None` 

**==> picture [48 x 48] intentionally omitted <==**

`For this exercise, you will need to retrieve the code from your previous exercise and create the` _calculator_ `_` _app_ `project. You can use the math_expressions library or an equivalent library.` 

Now it’s time to make your calculator work! You need to add the logic behind it. 

The TextFields created in the previous exercise must now display the expression and the result of the expression. 

- You must be able to perform the following operations: 

   - Addition 

   - Subtraction 

   - Multiplication 

   - Division 

- You can perform multiple operations in one expression (e.g., 1 + 2 * 3 - 5 / 2). 

- You must be able to enter a negative number (by pressing the “-” button before the number). 

- You must be able to enter decimal numbers. 

10 

Piscine Mobile - 0 

Introduction to Mobile Development 

- You must be able to delete the last character of the expression. 

- You must be able to clear the whole expression and result. 

Your result could look something like this: 

**==> picture [341 x 238] intentionally omitted <==**

Be careful—if you don’t thoroughly test your code, you might encounter issues. For example, an incorrect expression, division by 0, or very large numbers can cause problems. 

**==> picture [47 x 41] intentionally omitted <==**

```
YourapplicationmustNEVERcrash!
```

**==> picture [13 x 9] intentionally omitted <==**

**----- Start of picture text -----**<br>
11<br>**----- End of picture text -----**<br>


## **Chapter VII** 

## **Submission and peer-evaluation** 

Turn in your assignment in your `Git` repository as usual. Only the work inside your repository will be evaluated during the defense. Don’t hesitate to double check the names of your folders and files to ensure they are correct. 

**==> picture [48 x 47] intentionally omitted <==**

```
Theevaluationprocesswillhappenonthecomputeroftheevaluated
group.
```

12 

